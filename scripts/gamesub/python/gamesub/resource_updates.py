"""Build, apply and roll back versioned recognition data without changing the live matcher."""
import argparse
from contextlib import nullcontext
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import struct
import subprocess
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED

from . import prepare_resources as prep
from .resource_files import POSTING_FILES, RESOURCE_BUNDLES, RESOURCE_SIDECARS, bundle_paths, mapped
from .recognition_offers import DEVICE, REVISION, SAFE_ID, recognition_entries, valid_name
from .update_assets import DIGEST, document, fetch, integer, matches, need
from .update_workflow import VERSION_DIR, assert_selection, install_guard, select_assets, selection

SCHEMA = 'veyra.recognition-delta.v1'
PLAN = 'delta.json'
BLOCK = 4096
SCAN = 1024 * 1024
OFFSET = struct.Struct('<Q')
MAX_FILE = 64 * 1024**3
LOCALE = re.compile(r'[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8}){0,4}|default')
GROUPS = {field: names for field, (_, names) in RESOURCE_BUNDLES.items()}
SINGLES = {'database': 'tracks.sqlite', **RESOURCE_SIDECARS, 'police_metadata': 'metadata.sqlite'}
CANDIDATE = {f'index/{name}' for name in POSTING_FILES[1:]}
BACKENDS = {'compact', 'police_unified', 'police_target'}


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode('utf-8')


def packed_json(path):
    with path.open('rb') as stream:
        raw = stream.read(1024**2 + 1)
    need(len(raw) <= 1024**2, 'Recognition metadata is too large')
    return document(raw)


def manifest(path):
    raw = prep.plain(path).read_bytes()
    doc = document(raw)
    rows = doc.get('resources')
    need(doc.get('version') == 1 and isinstance(rows, list)
         and all(isinstance(r, dict) and isinstance(r.get('id'), str) for r in rows)
         and len({r['id'] for r in rows}) == len(rows), 'Invalid recognition manifest')
    return raw, doc


def selected(doc, resource):
    for row in doc['resources']:
        if row['id'] == resource:
            return row
    raise ValueError(f'Recognition resource is missing: {resource}')


def safe_path(root, name):
    need(isinstance(name, str) and re.fullmatch(r'[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*', name)
         and all(part not in ('.', '..') and not part.endswith('.') and not DEVICE.fullmatch(part)
                 for part in name.split('/')),
         'Unsupported recognition asset path')
    prep.plain_parent(root, name)
    return prep.plain(root/name)


def slots(row, root):
    need(row['backend'] in BACKENDS and row.get('references') is None,
         'This recognition layout requires a full resource install')
    paths = {}
    for field in SINGLES:
        if row.get(field) is not None:
            paths[field] = safe_path(root, row[field])
    for field, names in GROUPS.items():
        if row.get(field) is not None:
            loc = safe_path(root, row[field])
            for name, path in bundle_paths(loc, names).items():
                paths[f'{field}/{name}'] = prep.plain(path)
    subs = row.get('subtitles', {})
    if isinstance(subs, str):
        subs = {'default': subs}
    need(isinstance(subs, dict) and all(matches(LOCALE, k) for k in subs), 'Invalid bundled subtitle fields')
    paths.update({f'subtitles/{lang}': safe_path(root, val) for lang, val in subs.items()})
    for path in set(paths.values()):
        if path.suffix == '.sqlite':
            need(not any(os.path.lexists(str(path)+s) for s in ('-wal', '-shm', '-journal')),
                 'Close the subtitle worker and recover the existing SQLite journal first')
    return paths


def footprint(key):
    field, _, suffix = key.partition('/')
    if field in SINGLES and not suffix:
        return SINGLES[field]
    if field in GROUPS and suffix in GROUPS[field]:
        stem = 'data.postings' if field == 'index' else 'data'
        return f'{field}/{stem}.{suffix}'
    if field == 'subtitles' and matches(LOCALE, suffix):
        return f'subtitles/{suffix}.sqlite'
    raise ValueError(f'Unexpected recognition asset slot: {key}')


def shape(files):
    need(1 <= len(files) <= 120 and 'database' in files and 'config' in files
         and {f'index/{name}' for name in POSTING_FILES} <= files.keys(),
         'Incomplete recognition asset inventory')
    need(len({footprint(k).casefold() for k in files}) == len(files), 'Duplicate recognition asset paths')
    for field, names in GROUPS.items():
        keys = {key for key in files if key.startswith(field+'/')}
        need(not keys or keys == {f'{field}/{name}' for name in names}, f'Incomplete {field} bundle')


def valid_spec(spec):
    return (isinstance(spec, dict) and set(spec) == {'bytes', 'sha256'}
            and integer(spec['bytes'], 0) and spec['bytes'] <= MAX_FILE and matches(DIGEST, spec['sha256']))


def check_plan(plan):
    need(plan.get('schema') == SCHEMA and valid_name(SAFE_ID, plan.get('resource'))
         and valid_name(REVISION, plan.get('base')) and valid_name(REVISION, plan.get('target'))
         and plan['base'].casefold() != plan['target'].casefold()
         and plan.get('backend') in BACKENDS, 'Invalid recognition update version')
    before, after = plan['before'], plan['after']
    for specs in (before, after):
        need(isinstance(specs, dict) and all(valid_spec(s) for s in specs.values()), 'Invalid recognition hashes')
        shape(specs)
    if plan['backend'] in ('police_unified', 'police_target'):
        need('templates/templates.json' in after, 'Missing police waveform templates')
    need(plan['backend'] != 'police_unified' or 'track_index/index.json' in after, 'Missing police track index')
    aliases = plan['aliases']
    need(isinstance(aliases, dict) and all(k.startswith('subtitles/') and v.startswith('subtitles/')
         and v not in aliases and after[k] == after[v] for k, v in aliases.items()),
         'Invalid bundled subtitle aliases')


def write_blocks(source, target, payload):
    """Emit changed bytes at block offsets; the target length is in the manifest."""
    with (source.open('rb') if source else nullcontext(None)) as old, target.open('rb') as new:
        pos = 0
        while chunk := new.read(SCAN):
            previous = old.read(len(chunk)) if old else b''
            if chunk != previous:
                for start in range(0, len(chunk), BLOCK):
                    data = chunk[start:start+BLOCK]
                    if data != previous[start:start+len(data)]:
                        payload.write(OFFSET.pack(pos+start))
                        payload.write(data)
            pos += len(chunk)


def apply_blocks(payload, source, dest, size):
    # Read the old file only; never update SQLite pages or NPY arrays in place.
    with dest.open('xb') as out:
        if source:
            with source.open('rb') as old:
                remaining = size
                while remaining and (data := old.read(min(SCAN, remaining))):
                    out.write(data)
                    remaining -= len(data)
        out.truncate(size)
        last = -1
        while word := payload.read(OFFSET.size):
            need(len(word) == OFFSET.size, 'Truncated recognition delta record')
            offset, = OFFSET.unpack(word)
            need(last < offset < size and offset % BLOCK == 0, 'Invalid recognition delta position')
            length = min(size-offset, BLOCK)
            data = payload.read(length)
            need(len(data) == length, 'Truncated recognition delta data')
            out.seek(offset)
            out.write(data)
            last = offset


def entries(plan):
    before, after = plan['before'], plan['after']
    # A whole unchanged sidecar group can stay at its original path; groups
    # with one changed file must be co-located for the existing runtime reader.
    reused = {k for k in after if after[k] == before.get(k) and
              all(after[s] == before.get(s) for s in after if s.split('/')[0] == k.split('/')[0])}
    derived = CANDIDATE - reused if 'track_index/index.json' in after and 'index/index.json' not in reused else set()
    staged = after.keys() - reused - plan['aliases'].keys()
    blobs = {k for k in staged - derived if after[k] != before.get(k)}
    return reused, derived, staged, blobs


def blob_name(key):
    return 'blocks/' + footprint(key)


def check_index_binding(paths):
    index = paths.get('index/index.json')
    if index is not None:
        meta = packed_json(index)
        need(meta.get('binding') in ('metadata_sha256', 'resource_revision'),
             'Recognition delta target requires a content- or revision-bound compact index; '
             'rebuild the legacy timestamp-bound index before packaging')


def build(base, target, output, resource):
    _, old = manifest(base)
    _, new = manifest(target)
    a, b = selected(old, resource), selected(new, resource)
    need(a['backend'] == b['backend'], 'Backend changes require a full resource install')
    source, dest = slots(a, base.parent), slots(b, target.parent)
    check_index_binding(dest)

    def specs(paths):
        cache = {}
        for key, path in paths.items():
            if path not in cache:
                cache[path] = prep.file_spec(path)
            yield key, cache[path]

    aliases, by_path = {}, {}
    for key in sorted(dest, key=lambda k: (k == 'subtitles/default', k)):
        if key.startswith('subtitles/'):
            anchor = by_path.setdefault(dest[key], key)
            if anchor != key:
                aliases[key] = anchor
    plan = dict(schema=SCHEMA, resource=resource, backend=b['backend'],
                base=a['revision'], target=b['revision'], before=dict(specs(source)),
                after=dict(specs(dest)), aliases=aliases)
    check_plan(plan)
    _, _, _, blobs = entries(plan)
    with ZipFile(output, 'x', compression=ZIP_DEFLATED, compresslevel=6) as package:
        package.writestr(PLAN, encode(plan))
        for key in sorted(blobs):
            with package.open(blob_name(key), 'w', force_zip64=True) as stream:
                write_blocks(source.get(key), dest[key], stream)
    return plan


def load_plan(package):
    item = package.getinfo(PLAN)
    need(item.file_size <= 1024**2, 'Recognition update manifest is too large')
    plan = document(package.read(item))
    check_plan(plan)
    _, _, _, blobs = entries(plan)
    names = package.namelist()
    need(len(names) == len(blobs)+1 and set(names) == {PLAN, *(blob_name(k) for k in blobs)},
         'Unexpected entries in recognition update')
    for key in blobs:
        size = plan['after'][key]['bytes']
        need(package.getinfo(blob_name(key)).file_size <= size + ((size+BLOCK-1)//BLOCK)*OFFSET.size,
             'Recognition update payload exceeds its bound')
    return plan


def rebuild(scratch, after_paths):
    import numpy as np
    meta = packed_json(after_paths['index/index.json'])
    with (mapped(np.load(after_paths['track_index/offsets.npy'], mmap_mode='r', allow_pickle=False)) as offsets,
          mapped(np.load(after_paths['track_index/packed.npy'], mmap_mode='r', allow_pickle=False)) as track):
        need(offsets.dtype == np.dtype('<u4') and track.dtype == np.dtype('<u4')
             and offsets.ndim == track.ndim == 1 and len(offsets) >= 2 and offsets[0] == 0
             and offsets[-1] == len(track) == meta['source_rows'] and np.all(offsets[1:] >= offsets[:-1])
             and 1 <= meta['frame_bits'] <= 12, 'Invalid complete track index')
        # Reuse first-launch preparation's serialization. Index JSON is already staged.
        prep.rebuild_candidate(track, offsets, meta, scratch, 'index/data.')


def output_paths(plan, previous, version):
    reused, _, _, _ = entries(plan)
    paths = {key: previous[key] if key in reused else version/footprint(key) for key in plan['after']}
    for key, anchor in plan['aliases'].items():
        paths[key] = paths[anchor]
    return paths


def next_row(row, paths, root, revision):
    new = {k: v for k, v in row.items() if k not in (*GROUPS, *SINGLES, 'subtitles')}
    new['revision'] = revision
    for key, path in paths.items():
        field, _, name = key.partition('/')
        relative = path.relative_to(root).as_posix()
        if field == 'subtitles':
            new.setdefault('subtitles', {})[name] = relative
        elif field not in GROUPS or GROUPS[field][0] == name:
            new[field] = relative
    return new


def verify_files(paths, specs):
    seen = {}
    for key, spec in specs.items():
        path = paths[key]
        if path not in seen:
            seen[path] = prep.file_spec(path)
        need(seen[path] == spec, f'Recognition resource checksum differs: {key}')


def build_version(package, plan, base_paths, root, versions, version, raw, before, after):
    _, derived, staged, blobs = entries(plan)
    state = {'before': path_options(before), 'after': path_options(after), 'specs': plan['before']}
    if version.exists() or version.is_symlink():
        prep.plain(version, directory=True)
        need(packed_json(prep.plain(version/'previous.json')) == state,
             'An unrelated resource version already exists; use the full resource install')
        paths = output_paths(plan, base_paths, version)
        for asset in paths.values():
            prep.plain_parent(root, asset.relative_to(root))
        verify_files(paths, plan['after'])
        check_index_binding(paths)
        return
    required = sum(plan['after'][k]['bytes'] for k in staged)
    need(shutil.disk_usage(root).free >= required + 32*1024**2,
         f'Not enough free space for the new recognition library ({required:,} bytes plus working space)')
    with TemporaryDirectory(prefix='.stage-', dir=versions) as directory:
        scratch = Path(directory)
        for key in sorted(staged - derived):
            out = scratch/footprint(key)
            out.parent.mkdir(parents=True, exist_ok=True)
            if key in blobs:
                with package.open(blob_name(key)) as stream:
                    apply_blocks(stream, base_paths.get(key), out, plan['after'][key]['bytes'])
            else:
                shutil.copyfile(base_paths[key], out)
        paths = output_paths(plan, base_paths, scratch)
        # Validate the inputs before NumPy reads them and before allocating the
        # derived arrays. Validate the final output against the published bytes.
        verify_files(paths, {k: spec for k, spec in plan['after'].items() if k not in derived})
        check_index_binding(paths)
        if derived:
            rebuild(scratch, paths)
            verify_files(paths, {k: plan['after'][k] for k in derived})
        (scratch/'previous.json').write_bytes(encode(state))
        (scratch/'previous-resources.json').write_bytes(raw)
        scratch.rename(version)


def path_options(row):
    # These two fields are the user settings; an update/rollback keeps them.
    return {k: v for k, v in row.items() if k not in ('enabled', 'priority')}


def switch(path, raw, desired):
    need(path.read_bytes() == raw, 'Recognition manifest changed during update; retry')
    with TemporaryDirectory(prefix='.switch-', dir=path.parent) as d:
        out = Path(d)/path.name
        with out.open('wb') as handle:
            handle.write(desired)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(out, path)


def require_closed(*, launcher_pid=None):
    if os.name == 'nt':
        tasks = subprocess.check_output(['tasklist.exe', '/FO', 'CSV', '/NH'], timeout=15)
        players = re.findall(rb'^"(Veyra|veyra_qml_ui|veyra_update_worker)\.exe"(?:,"([0-9]+)")?',
                             tasks, re.I | re.M)
        need(not any(name.lower() != b'veyra' or not pid or int(pid) != launcher_pid for name, pid in players),
             'Close Veyra and its update worker before changing recognition resources')


def check_prepared(root):
    request = root/prep.REQUEST
    if request.exists() or request.is_symlink():
        ready = root/prep.READY
        need(ready.is_file() and prep.plain(request).read_bytes() == prep.plain(ready).read_bytes(),
             'Launch Veyra once to finish preparing the existing library, then close it and retry')


def change(root, package_path=None, *, resource=None, rollback=False, expected_sha=None, resources_path=None,
           launcher_pid=None):
    """Publish only the chosen row, with the previous complete library retained."""
    root = prep.plain(Path(root).absolute(), directory=True)
    require_closed(launcher_pid=launcher_pid)
    check_prepared(root)
    path = Path(resources_path).absolute() if resources_path is not None else root/prep.RESOURCE_MANIFEST
    need(path.parent == root, 'The active recognition manifest must belong to its resource root')
    with install_guard(root) as version_root:
        raw, doc = manifest(path)
        if rollback:
            need(valid_name(SAFE_ID, resource), 'Select a recognition resource to roll back')
            installed = selected(doc, resource)
            need(valid_name(REVISION, installed.get('revision')), 'Invalid installed recognition revision')
            prep.plain_parent(version_root, f"{resource}/{installed['revision']}/previous.json")
            version = version_root/resource/installed['revision']
            state = packed_json(prep.plain(version/'previous.json'))
            need(path_options(installed) == path_options(state['after']),
                 'Recognition resource was changed after the update')
            before_raw, before_doc = manifest(version/'previous-resources.json')
            before = selected(before_doc, resource)
            need(path_options(before) == state['before'], 'Invalid recognition rollback record')
            verify_files(slots(before, root), state['specs'])
            target = path_options(before)
            target.update({k: installed[k] for k in ('enabled', 'priority') if k in installed})
            doc['resources'][doc['resources'].index(installed)] = target
            switch(path, raw, before_raw if doc == before_doc else encode(doc))
            return dict(mode='rolled-back', resource=resource, revision=before['revision'],
                        can_rollback=can_rollback(root, target))

        if expected_sha is not None:
            need(matches(DIGEST, expected_sha) and prep.file_spec(Path(package_path))['sha256'] == expected_sha,
                 'Recognition update archive SHA-256 differs')
        with ZipFile(package_path) as package:
            plan = load_plan(package)
            need(resource is None or resource == plan['resource'], 'Recognition update is for a different resource')
            resource = plan['resource']
            installed = selected(doc, resource)
            if installed.get('revision') == plan['target']:
                verify_files(slots(installed, root), plan['after'])
                return dict(mode='current', resource=resource, revision=plan['target'],
                            can_rollback=can_rollback(root, installed))
            need(installed.get('revision') == plan['base'] and installed.get('backend') == plan['backend'],
                 'Wrong base recognition revision; use the matching update or the full recognition library')
            paths = slots(installed, root)
            need(paths.keys() == plan['before'].keys(), 'Installed recognition layout differs from the update')
            verify_files(paths, plan['before'])
            versions = version_root/resource
            versions.mkdir(exist_ok=True)
            prep.plain(versions, directory=True)
            version = versions/plan['target']
            updated = next_row(installed, output_paths(plan, paths, version), root, plan['target'])
            build_version(package, plan, paths, root, versions, version, raw, installed, updated)
            doc['resources'][doc['resources'].index(installed)] = updated
            switch(path, raw, encode(doc))
            return dict(mode='patch', resource=resource, revision=plan['target'],
                        from_revision=plan['base'], can_rollback=True)


def read_recognition_offer(offer_path):
    from .update_manager import MAX_MANIFEST, read_offer

    with prep.plain(Path(offer_path)).open('rb') as stream:
        raw = stream.read(MAX_MANIFEST+1)
    return read_offer(raw, None).get('database') or {}


def can_rollback(root, installed):
    if not (installed and valid_name(SAFE_ID, installed.get('id'))
            and valid_name(REVISION, installed.get('revision'))):
        return False
    row = f"{installed['id']}/{installed['revision']}/previous.json"
    try:
        receipt = safe_path(root, f'{VERSION_DIR}/{row}')
        return path_options(installed) == packed_json(receipt)['after']
    except (OSError, ValueError, KeyError, TypeError):
        return False


def recognition_plan(resources_path, database, resource=None):
    revisions, deltas = recognition_entries(database)
    if resource is not None:
        need(valid_name(SAFE_ID, resource), 'Invalid recognition resource ID')
    resources_path = Path(resources_path).absolute()
    _, doc = manifest(resources_path)
    installed = {row['id']: row for row in doc['resources']}
    requested = [resource] if resource is not None else sorted(revisions)
    results, selected_assets = {}, {}
    for rid in requested:
        row = installed.get(rid)
        current = row.get('revision') if row else None
        target = revisions.get(rid)
        result = {'mode': 'unpublished', 'can_rollback': can_rollback(resources_path.parent, row)}
        if target is not None:
            if current == target:
                result.update(mode='current', revision=target)
            else:
                patches = [dict(a, from_revision=a['base'], to_revision=a['target'])
                           for a in deltas if a['resource'] == rid]
                # A recognition delta reconstructs a complete version. Select a
                # direct exact-base update; never activate intermediate versions.
                assets = select_assets(current, target, patches, allow_chain=False)
                result.update(mode='full-required', revision=target, from_revision=current)
                if database.get('url'):
                    result['full_url'] = database['url']
                if assets and row and row.get('backend') in BACKENDS:
                    asset, = assets
                    token = selection(['recognition', rid], current, target, assets)
                    result.update(mode='available', method='patch', bytes=asset['bytes'], selection=token)
                    selected_assets[rid] = asset
        results[rid] = result
    return results, selected_assets


def from_offer(root, offer_path, resource, *, resources_path=None, expected_selection=None, launcher_pid=None):
    """Install one exact-base delta from the signed component announcement."""
    require_closed(launcher_pid=launcher_pid)
    need(valid_name(SAFE_ID, resource), 'Select a recognition resource from the offer')
    path = Path(resources_path).absolute() if resources_path is not None else root/prep.RESOURCE_MANIFEST
    database = read_recognition_offer(offer_path)
    decisions, assets = recognition_plan(path, database, resource)
    decision = decisions[resource]
    assert_selection(expected_selection, decision.get('selection'))
    if decision['mode'] == 'current':
        return dict(decision, resource=resource)
    need(decision['mode'] == 'available', 'No delta for this revision; use the full recognition library')
    asset = assets[resource]
    with TemporaryDirectory(prefix='.download-', dir=root) as tmp:
        package_path = Path(tmp)/'update.zip'
        fetch(asset, None, package_path)
        with ZipFile(package_path) as package:
            plan = load_plan(package)
        need((plan['resource'], plan['base'], plan['target']) == (resource, asset['base'], asset['target']),
             'Recognition update does not match the signed offer')
        return change(root, package_path, resources_path=path, resource=resource, launcher_pid=launcher_pid)


def arguments(parser):
    parser.add_argument('--install-root', type=Path, required=True, help='GameSub folder with the active resources.json')
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--package', type=Path, help='Local recognition delta ZIP')
    source.add_argument('--offer', type=Path, help='Cached signed component offer (.updates/offer.json)')
    source.add_argument('--rollback', action='store_true')
    parser.add_argument('--resource', help='Resource ID for signed offers and rollback')
    parser.add_argument('--sha256', help='Expected SHA-256 for a local ZIP')


def run(args):
    need(not args.sha256 or args.package is not None, '--sha256 requires --package')
    if args.offer:
        return from_offer(prep.plain(args.install_root.absolute(), directory=True), args.offer, args.resource)
    return change(args.install_root, args.package, resource=args.resource, rollback=args.rollback,
                  expected_sha=args.sha256)


ERRORS = (BadZipFile, OSError, ValueError, KeyError, TypeError, AttributeError, sqlite3.Error,
          subprocess.SubprocessError, ImportError, OverflowError)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    arguments(parser)
    try:
        print(json.dumps(run(parser.parse_args(argv))))
    except ERRORS as exc:
        parser.exit(1, f'Recognition update: {exc}\n')


if __name__ == '__main__':
    main()
