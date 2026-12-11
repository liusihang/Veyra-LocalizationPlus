// SPDX-License-Identifier: GPL-3.0-only
.pragma library

// HUD messages are separate from the timed subtitle database.
const messages = {
    en: {now:"Now", radio:"Radio", podcast:"Podcast", npc:"Pedestrian", dispatcher:"Dispatch",
        officer:"Officer", air_dispatch:"Air support", military:"Military", air_unit:"Air unit",
        police:"Police radio", provisional:"Tentative", visual:"Visual pursuit", regained:"Visual regained",
        lost:"Visual lost", reported:"Incident reported", suspected:"Possible sighting", active:"Searching",
        ordered:"Search ordered", standdown:"Stand-down ordered", pending:"Awaiting {unit}",
        incoming:"{unit} en route", on_scene:"{unit} on scene", leaving:"{unit} leaving",
        withdrawn:"{unit} withdrawn", unavailable:"{unit} unavailable", deploying:"{unit} deploying",
        additional:"Additional {unit} requested", roadblock_pending:"Roadblock requested",
        roadblock_set:"Roadblock set", inactive:"Inactive", responding:"Responding",
        search_report:"Search report", location:"Known location", deployment_location:"Deployment site",
        swat:"SWAT", tactical:"Tactical unit", noose:"NOOSE", roadblock:"Roadblock", k9:"K-9",
        maritime:"Marine unit", coast_guard:"Coast Guard", tank:"Tank", support:"Support",
        witness:"Witness", cctv:"CCTV", tracker:"Tracker"},
    zh: {roadblock:"路障", support:"支援", radio:"电台", podcast:"播客", npc:"路人", dispatcher:"调度中心", officer:"警员",
        air_dispatch:"空中支援", military:"军方", air_unit:"空中单位", police:"警频",
        provisional:"暂定", visual:"目视追捕", regained:"重新目视", lost:"失去目视", reported:"接到报案",
        suspected:"疑似发现", active:"搜寻中", ordered:"已下达搜索指令", standdown:"已下达撤回指令",
        inactive:"未激活", responding:"正在响应", search_report:"搜索通报", location:"已知位置",
        deployment_location:"警力部署点"},
    ko: {now:"방금", radio:"라디오", podcast:"팟캐스트", npc:"행인", dispatcher:"상황실", officer:"경찰관",
        air_dispatch:"항공 지원", military:"군", air_unit:"항공대", police:"경찰 무전", provisional:"잠정",
        visual:"용의자 추적 중", regained:"용의자 재포착", lost:"용의자를 놓침", reported:"신고 접수",
        active:"수색 중", incoming:"{unit} 이동 중", on_scene:"{unit} 현장 도착", roadblock:"도로 차단",
        roadblock_pending:"도로 차단 요청", roadblock_set:"도로 차단 완료", support:"지원"},
    ja: {now:"たった今", radio:"ラジオ", podcast:"ポッドキャスト", npc:"通行人", dispatcher:"指令室", officer:"警察官",
        air_dispatch:"航空支援", military:"軍", air_unit:"航空隊", police:"警察無線", provisional:"暫定",
        visual:"容疑者を追跡中", regained:"容疑者を再確認", lost:"容疑者を見失った", reported:"通報を受理",
        active:"捜索中", incoming:"{unit}が移動中", on_scene:"{unit}が現場に到着", roadblock:"道路封鎖",
        roadblock_pending:"道路封鎖を要請", roadblock_set:"道路封鎖完了", support:"支援"},
    fa: {now:"اکنون", radio:"رادیو", podcast:"پادکست", npc:"عابر", dispatcher:"مرکز فرماندهی", officer:"افسر",
        air_dispatch:"پشتیبانی هوایی", military:"ارتش", air_unit:"واحد هوایی", police:"بی‌سیم پلیس",
        provisional:"موقت", visual:"تعقیب با دید مستقیم", regained:"هدف دوباره دیده شد", lost:"هدف از دید خارج شد",
        reported:"گزارش دریافت شد", active:"در حال جست‌وجو", incoming:"{unit} در راه است",
        on_scene:"{unit} در محل حاضر است", roadblock:"انسداد جاده", roadblock_pending:"درخواست انسداد جاده",
        roadblock_set:"جاده مسدود شد", support:"پشتیبانی"},
    ar: {now:"الآن", radio:"الراديو", podcast:"بودكاست", npc:"عابر", dispatcher:"غرفة العمليات", officer:"ضابط",
        air_dispatch:"دعم جوي", military:"الجيش", air_unit:"وحدة جوية", police:"لاسلكي الشرطة",
        provisional:"مؤقت", visual:"مطاردة مرئية", lost:"فُقد الاتصال البصري", active:"جارٍ البحث",
        incoming:"{unit} في الطريق", on_scene:"وصلت {unit} إلى الموقع", support:"الدعم"}
}
const units = {"警力":"police", "特警":"swat", "战术单位":"tactical", "国安局":"noose", "空中单位":"air_unit",
    "军方":"military", "军方增援":"military", "路障":"roadblock", "roadblocks":"roadblock", "警犬":"k9", "警犬单位":"k9",
    "水上单位":"maritime", "海岸警卫队":"coast_guard", "坦克":"tank", "坦克支援":"tank",
    "增援":"support"}
function base(locale) { return String(locale || "zh-Hans").split("-")[0].toLowerCase() }
function text(locale, key, params) {
    const message = (messages[base(locale)] || messages.en)[key] || messages.en[key] || ""
    return message.replace(/\{([a-z_]+)\}/g, (_, name) => String(params && params[name] || ""))
}
function unitId(item) { return item && (item.unitId || units[item.unit] || item.unit) || "support" }
// Resolve the UI locale, not the independently selected subtitle pack.
function cardFontLocale(locale) {
    const tag = String(locale || "zh-Hans").toLowerCase().replace(/_/g, "-")
    const language = base(tag)
    if (language !== "zh") return language
    if (/(?:^|-)hans(?:-|$)/.test(tag)) return "zh-Hans"
    if (/(?:^|-)(?:hk|mo)(?:-|$)/.test(tag)) return "zh-HK"
    if (/(?:^|-)(?:hant|tw)(?:-|$)/.test(tag)) return "zh-Hant"
    return "zh-Hans"
}
function hasHan(text) { return /[\u3400-\u9fff\uf900-\ufaff\u{20000}-\u{323af}]/u.test(String(text || "")) }
function hasKana(text) { return /[\u3041-\u3096\u30a1-\u30fa\uff66-\uff9d]/.test(String(text || "")) }
function hasHangul(text) { return /[\u1100-\u11ff\u3130-\u318f\ua960-\ua97f\uac00-\ud7ff]/.test(String(text || "")) }
// Han appears in Japanese and Korean too. Keep those runs on their own style.
function isChineseCaption(text, locale) {
    return hasHan(text) && base(locale) !== "ja" && !hasKana(text) && !hasHangul(text)
}
function isRtl(locale) { return ["ar","fa","ur","he"].indexOf(base(locale)) !== -1 }

function captionFamily(locale, arabicFont) {
    if (isRtl(locale) && arabicFont) return arabicFont
    return Qt.application.font.family
}
