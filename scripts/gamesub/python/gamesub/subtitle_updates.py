"""Offline updater for independent GameSub subtitle resources (protocol 1)."""
from contextlib import closing, contextmanager
import gzip
from heapq import heappop, heappush
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener

DEFAULT_INDEX = ('https://github.com/liusihang/GTAVI-LocalizationPlus-Translations'
                 '/releases/latest/download/index.json')
API = 1
MAX_INDEX = 8 * 1024**2
MAX_PATCH = 32 * 1024**2
MAX_DATABASE = 4 * 1024**3
SAFE_ID = re.compile(r'[A-Za-z0-9_-]+')
SAFE_LOCALE = re.compile(r'[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8}){0,3}')
DIGEST = re.compile(r'[0-9a-f]{64}')
FILENAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,240}')
TIERS = ('approved', 'community')


def integer(value, minimum=1):
    return type(value) is int and minimum <= value <= 2**63 - 1


def need(ok, message):
    if not ok:
        raise ValueError(message)


def matches(regex, value):
    return isinstance(value, str) and regex.fullmatch(value) is not None


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        need(key not in result, f'duplicate JSON key: {key}')
        result[key] = value
    return result


def document(data):
    value = json.loads(data.decode('utf-8'), object_pairs_hook=unique_object)
    need(isinstance(value, dict), 'expected a JSON object')
    return value


def secure_url(url):
    parsed = urlsplit(url)
    need(parsed.scheme == 'https' and parsed.hostname and not parsed.username and not parsed.password,
         'update downloads require HTTPS')
    return parsed


class HttpsRedirects(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        secure_url(newurl)
        return super().redirect_request(request, fp, code, msg, headers, newurl)


def read_index(location):
    if location.startswith('https://'):
        secure_url(location)
        with build_opener(HttpsRedirects()).open(location, timeout=30) as response:
            data = response.read(MAX_INDEX + 1)
        parent = None
    else:
        path = Path(location).resolve()
        with path.open('rb') as stream:
            data = stream.read(MAX_INDEX + 1)
        parent = path.parent
    need(len(data) <= MAX_INDEX, 'subtitle index is too large')
    root = document(data)
    need(root.get('schema_version') == 1 and root.get('update_format') == 1
         and integer(root.get('minimum_player_api')) and root['minimum_player_api'] <= API,
         'subtitle index requires a different updater API')
    need(isinstance(root.get('packs'), list), 'missing subtitle pack index')
    seen = set()
    for row in root['packs']:
        validate_row(row, online=parent is None)
        key = (row['locale'].lower(), row['resource_id'], row['tier'])
        need(key not in seen, 'duplicate subtitle update stream')
        seen.add(key)
    return root, parent


def validate_asset(asset, upper, *, online):
    need(isinstance(asset, dict) and matches(FILENAME, asset.get('filename'))
         and matches(DIGEST, asset.get('sha256')) and integer(asset.get('bytes'))
         and asset['bytes'] <= upper + 1024**2
         and integer(asset.get('uncompressed_bytes')) and asset['uncompressed_bytes'] <= upper
         and integer(asset.get('from_revision')) and integer(asset.get('to_revision'))
         and isinstance(asset.get('url'), str), 'malformed subtitle asset')
    if online or asset['url']:
        secure_url(asset['url'])
    return asset


def validate_row(row, *, online=False):
    need(isinstance(row, dict) and matches(SAFE_LOCALE, row.get('locale'))
         and matches(SAFE_ID, row.get('resource_id')) and row.get('tier') in TIERS
         and isinstance(row.get('audio_revision'), str) and bool(row['audio_revision'])
         and matches(DIGEST, row.get('structure_sha256')) and integer(row.get('resource_revision'))
         and isinstance(row.get('patches'), list), 'malformed subtitle update stream')
    tip = row['resource_revision']
    full = validate_asset(row.get('baseline'), MAX_DATABASE, online=online)
    need(full['to_revision'] == full['from_revision'] == tip, 'invalid baseline revision')
    edges = set()
    for item in row['patches']:
        patch = validate_asset(item, MAX_DATABASE, online=online)
        edge = patch['from_revision'], patch['to_revision']
        need(edge not in edges and edge[0] < edge[1] <= tip and integer(patch.get('changes')),
             'invalid patch revision range or count')
        edges.add(edge)


def plan(row, revision):
    """Find the cheapest available forward chain; prefer the baseline on ties."""
    full = row['baseline']
    tip = row['resource_revision']
    if revision == tip:
        return []
    if revision is None:
        return [full]
    edges = {}
    for patch in row['patches']:
        if patch['uncompressed_bytes'] <= MAX_PATCH:
            edges.setdefault(patch['from_revision'], []).append(patch)
    costs = {revision: 0}
    queue = [(0, revision)]
    previous = {}
    while queue:
        cost, version = heappop(queue)
        if version == tip:
            chain = []
            while version != revision:
                asset = previous[version]
                chain.append(asset)
                version = asset['from_revision']
            return chain[::-1]
        if cost != costs[version]:
            continue
        for asset in edges.get(version, ()):
            new_cost = cost + asset['bytes']
            after = asset['to_revision']
            if new_cost < costs.get(after, full['bytes']):
                costs[after] = new_cost
                previous[after] = asset
                heappush(queue, (new_cost, after))
    return [full]


@contextmanager
def asset_source(asset, parent):
    local = parent / asset['filename'] if parent else None
    if local is not None and local.is_file() and local.resolve().parent == parent:
        with local.open('rb') as stream:
            yield stream
    elif asset['url']:
        secure_url(asset['url'])
        with build_opener(HttpsRedirects()).open(asset['url'], timeout=30) as stream:
            yield stream
    else:
        raise FileNotFoundError(asset['filename'])


def copy_bounded(source, output, size, digest=None):
    received = 0
    while chunk := source.read(min(1024**2, size - received + 1)):
        received += len(chunk)
        need(received <= size, 'subtitle asset exceeds advertised size')
        if digest:
            digest.update(chunk)
        output.write(chunk)
    need(received == size, 'incomplete subtitle asset')


def fetch(asset, parent, path):
    digest = hashlib.sha256()
    with asset_source(asset, parent) as source, path.open('wb') as output:
        copy_bounded(source, output, asset['bytes'], digest)
    need(digest.hexdigest() == asset['sha256'], f'SHA-256 mismatch: {asset["filename"]}')


def open_db(path, mode):
    db = sqlite3.connect(path.resolve().as_uri() + f'?mode={mode}', uri=True, timeout=5)
    db.execute('PRAGMA trusted_schema=OFF')
    return db


def db_meta(db):
    return dict(db.execute('SELECT key,value FROM meta'))


def binding(row):
    return dict(resource_id=row['resource_id'], locale=row['locale'], pack_tier=row['tier'],
                audio_revision=row['audio_revision'], structure_sha256=row['structure_sha256'])


def compatible(meta, row):
    keys = binding(row)
    keys['language'] = keys.pop('locale')
    return meta.get('subtitle_db_format') == '1' and all(meta.get(key) == value for key, value in keys.items())


def current_revision(meta):
    value = meta.get('resource_revision')
    if isinstance(value, str) and re.fullmatch(r'[1-9][0-9]{0,18}', value) and integer(int(value)):
        return int(value)
    return None


def decode_patch(path, asset, row):
    with gzip.open(path, 'rb') as stream:
        data = stream.read(asset['uncompressed_bytes'] + 1)
    need(len(data) == asset['uncompressed_bytes'], 'wrong patch decompressed size')
    patch = document(data)
    expected = dict(binding(row), patch_format=1, from_revision=asset['from_revision'],
                    to_revision=asset['to_revision'])
    need(all(type(patch.get(key)) is type(value) and patch[key] == value for key, value in expected.items()),
         'patch targets a different resource or revision')
    need(isinstance(patch.get('changes'), list) and len(patch['changes']) == asset['changes'],
         'wrong patch operation count')
    return patch


def apply_chain(path, row, patches):
    with closing(open_db(path, 'rw')) as db, db:
        db.execute('BEGIN IMMEDIATE')
        meta = db_meta(db)
        need(compatible(meta, row), 'installed SQLite baseline is incompatible')
        revision = current_revision(meta)
        for patch in patches:
            need(revision == patch['from_revision'], 'patch does not start at installed revision')
            seen = set()
            for edit in patch['changes']:
                need(isinstance(edit, dict) and isinstance(edit.get('cue_id'), str)
                     and 0 < len(edit['cue_id']) <= 512 and integer(edit.get('source_rev')),
                     'invalid cue identity in patch')
                cue_id = edit['cue_id']
                need(cue_id not in seen, 'duplicate cue in patch')
                seen.add(cue_id)
                if edit.get('op') == 'set_translation':
                    value = edit.get('text')
                    need(isinstance(value, str) and value.strip() and '\x00' not in value, 'invalid translation')
                elif edit.get('op') == 'clear_translation':
                    need('text' not in edit, 'clear_translation cannot carry text')
                    value = ''
                else:
                    raise ValueError('unsupported patch operation')
                result = db.execute('UPDATE subtitle_cue SET zh=? WHERE cue_id=? AND source_rev=?',
                                    (value, cue_id, edit['source_rev']))
                need(result.rowcount == 1, f'cue identity or source revision does not match: {cue_id}')
            revision = patch['to_revision']
        need(revision == row['resource_revision'], 'patch chain did not reach advertised revision')
        updated = db.execute("UPDATE meta SET value=? WHERE key='resource_revision'", (str(revision),))
        need(updated.rowcount == 1, 'missing installed revision')


def install_baseline(path, row, parent, temp):
    asset = row['baseline']
    download = temp / 'baseline.gz'
    fetch(asset, parent, download)
    candidate = temp / 'baseline.sqlite'
    with gzip.open(download, 'rb') as source, candidate.open('wb') as output:
        copy_bounded(source, output, asset['uncompressed_bytes'])
        output.flush()
        os.fsync(output.fileno())
    with closing(open_db(candidate, 'ro')) as db:
        meta = db_meta(db)
        need(compatible(meta, row) and current_revision(meta) == row['resource_revision'],
             'baseline does not match its index')
        db.execute('SELECT audio_id,a,b,src,zh,speaker,cue_id,source_rev FROM subtitle_cue LIMIT 0')
        need(db.execute('PRAGMA quick_check(1)').fetchone() == ('ok',), 'baseline SQLite integrity check failed')
    # Never replace a live WAL database or detach its recovery journal.
    need(not any(path.with_name(path.name + suffix).exists()
                 for suffix in ('-wal', '-shm', '-journal')), 'close GameSub and recover the SQLite journal first')
    candidate.replace(path)


def update_resource(root, row, parent, *, force_full=False):
    validate_row(row)
    root = Path(root).resolve()
    parent = Path(parent).resolve() if parent is not None else None
    target = root / 'languages' / row['locale'] / (row['resource_id'] + '.sqlite')
    need(target.resolve() == target.absolute(), 'subtitle installation must not traverse links')
    target.parent.mkdir(parents=True, exist_ok=True)
    lock = target.parent / '.subtitle-update-lock.sqlite'
    need(not lock.is_symlink(), 'invalid subtitle update lock path')
    with closing(sqlite3.connect(lock, timeout=2)) as guard, guard:
        guard.execute('BEGIN IMMEDIATE')
        installed = None
        if target.is_file():
            try:
                with closing(open_db(target, 'ro')) as db:
                    installed = db_meta(db)
            except sqlite3.Error:
                pass  # A verified baseline can repair an unreadable database.
        observed = current_revision(installed or {})
        same_stream = installed and all(installed.get(k) == v for k, v in (
            ('resource_id', row['resource_id']), ('language', row['locale']), ('pack_tier', row['tier'])))
        if installed and installed.get('pack_tier') in TIERS and installed['pack_tier'] != row['tier']:
            raise ValueError('installed tier differs; remove the old tier before switching')
        if same_stream and observed and observed > row['resource_revision']:
            return {'mode': 'newer', 'revision': observed}
        revision = observed if installed and compatible(installed, row) else None
        chain = [row['baseline']] if force_full else plan(row, revision)
        if not chain:
            return {'mode': 'current', 'revision': revision}
        recovered = None
        with TemporaryDirectory(prefix='.subtitle-update-', dir=target.parent) as directory:
            temp = Path(directory)
            if chain != [row['baseline']]:
                try:
                    patches = []
                    for asset in chain:
                        download = temp / 'patch.gz'
                        fetch(asset, parent, download)
                        patches.append(decode_patch(download, asset, row))
                    apply_chain(target, row, patches)
                    return {'mode': 'patch', 'revision': row['resource_revision'],
                            'bytes': sum(asset['bytes'] for asset in chain)}
                except (OSError, EOFError, ValueError, sqlite3.Error) as exc:
                    recovered = str(exc)
            install_baseline(target, row, parent, temp)
        return {'mode': 'baseline', 'revision': row['resource_revision'],
                'bytes': row['baseline']['bytes'], **({'recovered_from': recovered} if recovered else {})}


def update(resources_path, install_root, locale, location, tier='approved', rid=None, *, force_full=False):
    from .resources import load_resources
    index, parent = read_index(location)
    resources = load_resources(resources_path, locale, issues=[])
    resource_map = {}
    for resource in resources:
        try:
            with closing(open_db(resource.database, 'ro')) as db:
                meta = db_meta(db)
                if meta.get('resource_id') == resource.id:
                    resource_map[resource.id] = meta.get('audio_revision')
        except sqlite3.Error:
            # A broken, unrelated recognition library must not block other resources.
            continue
    results = {}
    for row in index['packs']:
        name = row['resource_id']
        if row['locale'].casefold() != locale.casefold() or row['tier'] != tier or (rid and name != rid):
            continue
        if resource_map.get(name) != row['audio_revision']:
            results[name] = {'mode': 'incompatible-audio'}
            continue
        results[name] = update_resource(Path(install_root).resolve(), row, parent, force_full=force_full)
    need(bool(results), 'no subtitle resource matches the requested locale and tier')
    return results
