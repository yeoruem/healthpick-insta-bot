# 인스타 캐러셀(그림+영상 섞기)·릴스(파일럿 포함) 올리기 — 깃허브 자동 실행(Actions)용
# 사용:
#   python carousel.py queue/파일.json --dry-run   → 묶음(컨테이너)만 만들고 확인, 게시 안 함
#   python carousel.py --due                        → queue 안에서 지금 올릴 시간이 된 것만 게시
#   python carousel.py --accounts                   → 토큰으로 올릴 수 있는 페이지·인스타 계정 목록만 보여 줌
# 토큰은 환경변수 IG_TOKEN, 계정 번호는 IG_USER_ID (깃허브 비밀 저장 칸에 넣음)
# 다른 인스타 계정(예: 일본어 healthpick_note.jp)에 올릴 글은 JSON에 "account": "healthpick_note.jp"
#   → 그 계정 전용 토큰(ACCOUNT_TOKENS, 예: 비밀 칸 IG_TOKEN_JP)이 있으면 그 토큰으로, 없으면 기본 토큰으로
#     그 아이디의 인스타 계정 번호를 찾아 씀(페이지 토큰이면 그 페이지에 연결된 인스타, 사용자 토큰이면 페이지 목록에서)
import os, sys, json, time, glob, datetime, argparse, urllib.parse, urllib.request

TOKEN_MAIN = os.environ.get("IG_TOKEN", "").strip()
TOKEN = TOKEN_MAIN
IG_MAIN = os.environ.get("IG_USER_ID", "").strip()
IG = IG_MAIN
MAIN_NAMES = ("", "healthpick_note")
ACCOUNT_TOKENS = {"healthpick_note.jp": "IG_TOKEN_JP"}
# 계정 번호를 이미 아는 계정(비밀 아님). 토큰으로 바로 열리면 아래 찾기 과정을 건너뜀
ACCOUNT_IDS = {"healthpick_note.jp": "17841477107119550"}
_found = {}


def api_for(tok):
    # 페이스북 로그인으로 받은 토큰(EAA로 시작)은 graph.facebook.com, 인스타 로그인 토큰(IG로 시작)은 graph.instagram.com
    return "https://graph.facebook.com/v23.0" if tok.startswith("EAA") else "https://graph.instagram.com/v23.0"


API = api_for(TOKEN)
KST = datetime.timezone(datetime.timedelta(hours=9))


def set_token(tok):
    global TOKEN, API
    TOKEN, API = tok, api_for(tok)


def call(method, path, **params):
    params["access_token"] = TOKEN
    data = urllib.parse.urlencode(params).encode()
    url = f"{API}/{path}"
    if method == "GET":
        req = urllib.request.Request(url + "?" + data.decode())
    elif params.get("upload_type") == "resumable":   # 직접 올리기는 값을 주소에 붙여야 받아줌
        req = urllib.request.Request(url + "?" + data.decode(), data=b"", method="POST")
    else:
        req = urllib.request.Request(url, data=data, method="POST")
    for attempt in range(8):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")
            body = body.replace(TOKEN, "***") if TOKEN else body
            # 호출 한도(code 4·17·32·613) 같은 잠깐 오류는 기다렸다 다시
            if ('"is_transient":true' in body or '"code":4,' in body or '"code":17,' in body) and attempt < 7:
                print(f"  잠깐 오류(호출 한도) → {60 * (attempt + 1)}초 기다렸다 다시", flush=True)
                time.sleep(60 * (attempt + 1))
                continue
            raise SystemExit(f"[오류] {method} {path} → {e.code} {body[:600]}")


def list_accounts():
    """토큰의 페이스북 페이지마다 연결된 인스타 계정(아이디·번호)."""
    out = []
    # me/accounts = 내가 관리하는 페이지, me/assigned_pages = 비즈니스 관리자 '시스템 사용자'에게 맡긴 페이지
    for edge in ("me/accounts", "me/assigned_pages"):
        after = None
        for _ in range(20):
            p = dict(fields="name,instagram_business_account{id,username}", limit="100")
            if after:
                p["after"] = after
            try:
                r = call("GET", edge, **p)
            except SystemExit as e:
                if edge != "me/accounts":
                    print(f"  ({edge} 읽기 실패: {str(e)[:200]})", flush=True)
                    break
                raise
            for pg in r.get("data", []):
                ig = pg.get("instagram_business_account") or {}
                row = (pg.get("name", ""), ig.get("username", ""), ig.get("id", ""))
                if row not in out:
                    out.append(row)
            after = (r.get("paging") or {}).get("cursors", {}).get("after")
            if not (r.get("paging") or {}).get("next"):
                break
    # 비즈니스 관리자로 준 페이지는 위 목록에 안 나옴 → 토큰 정보(granular_scopes)에 적힌 인스타 계정 번호로 찾음
    seen = {iid for _, _, iid in out if iid}
    try:
        info = call("GET", "debug_token", input_token=TOKEN).get("data", {})
    except SystemExit as e:
        print(f"  (토큰 정보 읽기 실패: {e})", flush=True)
        info = {}
    for sc in info.get("granular_scopes", []):
        if not sc.get("scope", "").startswith("instagram_"):
            continue
        for iid in sc.get("target_ids", []):
            if iid in seen:
                continue
            seen.add(iid)
            try:
                user = call("GET", iid, fields="username").get("username", "")
                out.append(("(토큰에 직접 들어 있는 계정)", user, iid))
                continue
            except SystemExit:
                pass
            try:   # 번호가 인스타 계정이 아니라 페이지 번호인 경우
                pg = call("GET", iid, fields="name,instagram_business_account{id,username}")
                ig = pg.get("instagram_business_account") or {}
                if ig.get("id") and ig["id"] not in seen:
                    seen.add(ig["id"])
                    out.append((pg.get("name", ""), ig.get("username", ""), ig["id"]))
            except SystemExit:
                pass
    return out


def me_info():
    """토큰 주인(사용자 또는 페이지) 이름과, 페이지 토큰이면 그 페이지에 연결된 인스타."""
    try:
        return call("GET", "me", fields="id,name,instagram_business_account{id,username}")
    except SystemExit:
        try:
            return call("GET", "me", fields="id,name")
        except SystemExit as e:
            return {"error": str(e)}


def discover(name):
    """기본 인스타 계정으로 다른 프로페셔널 계정의 번호 찾기(business_discovery). 개인 계정이면 못 찾음."""
    try:
        r = call("GET", IG_MAIN, fields=f"business_discovery.username({name}){{id,username}}")
        return (r.get("business_discovery") or {}).get("id", "")
    except SystemExit as e:
        print(f"  (@{name} 찾기 실패: {str(e)[:200]})", flush=True)
        return ""


def can_use(iid):
    """지금 토큰으로 그 인스타 계정을 직접 다룰 수 있는지(게시하려면 필요)."""
    try:
        return call("GET", iid, fields="id,username").get("username", "")
    except SystemExit as e:
        print(f"  (계정 {iid} 접근 안 됨: {str(e)[:200]})", flush=True)
        return ""


def use_account(post):
    """글의 "account"에 맞춰 토큰과 올릴 인스타 계정 번호(IG)를 고른다. 없으면 기본 계정."""
    global IG
    name = (post.get("account") or "").strip().lstrip("@")
    if name in MAIN_NAMES:
        set_token(TOKEN_MAIN)
        IG = IG_MAIN
        return
    env = ACCOUNT_TOKENS.get(name, "")
    tok = os.environ.get(env, "").strip() if env else ""
    set_token(tok or TOKEN_MAIN)
    key = (name, TOKEN)
    known = ACCOUNT_IDS.get(name, "")
    if key not in _found and known and can_use(known) == name:
        _found[key] = known
    if key not in _found:
        ig = (me_info().get("instagram_business_account") or {})
        if ig.get("username") == name:
            _found[key] = ig["id"]
        else:
            for _, user, iid in list_accounts():
                if user == name:
                    _found[key] = iid
                    break
        if not _found.get(key):   # 시스템 사용자 토큰: 계정 번호를 찾고, 이 토큰으로 다룰 수 있는지 확인
            tok = TOKEN
            set_token(TOKEN_MAIN)
            iid = discover(name)
            set_token(tok)
            if iid and can_use(iid) == name:
                _found[key] = iid
    if not _found.get(key):
        set_token(TOKEN_MAIN)
        hint = f"깃허브 비밀 칸 {env}에 그 계정 페이지의 토큰을 넣어 주세요" if env and not tok else "토큰을 받을 때 그 계정의 페이스북 페이지를 골라 주세요"
        raise SystemExit(f"[오류] 토큰으로 @{name} 계정을 못 찾음 → {hint}")
    IG = _found[key]
    print(f"  올릴 계정: @{name}{' (전용 토큰)' if tok else ''}", flush=True)


def wait_ready(cid, what):
    for _ in range(40):  # 최대 약 10분, 호출 한도 아끼려고 15초마다 확인
        time.sleep(15)
        st = call("GET", cid, fields="status_code,status")
        code = st.get("status_code")
        if code == "FINISHED":
            return
        if code in ("ERROR", "EXPIRED"):
            raise SystemExit(f"[오류] {what} 처리 실패: {st.get('status')}")
    raise SystemExit(f"[오류] {what} 처리 시간이 너무 김")


def upload_file(cid, path):
    """rupload 로 영상 파일을 직접 보냄."""
    data = open(path, "rb").read()
    req = urllib.request.Request(f"https://rupload.facebook.com/ig-api-upload/v23.0/{cid}", data=data, method="POST",
                                 headers={"Authorization": f"OAuth {TOKEN}", "offset": "0", "file_size": str(len(data))})
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                print(f"  영상 파일 보냄 ({len(data) // 1000}KB): {r.read()[:120]!r}", flush=True)
                return
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace").replace(TOKEN, "***")
            if attempt < 4:
                print(f"  파일 보내기 실패 {e.code} → 30초 뒤 다시: {body[:200]}", flush=True)
                time.sleep(30)
                continue
            raise SystemExit(f"[오류] 파일 보내기 {e.code} {body[:500]}")


def build_reel(post):
    """릴스 하나(파일럿 가능)를 만든다(게시는 안 함).
    post 예: {"kind": "REELS", "video": "https://...mp4", "trial": "MANUAL"|"SS_PERFORMANCE"|없음}"""
    params = dict(media_type="REELS", caption=post.get("caption", ""), share_to_feed="true")
    if post.get("file"):   # 저장소 안 영상 파일을 인스타에 직접 올림(공개 주소 필요 없음)
        params["upload_type"] = "resumable"
    else:
        params["video_url"] = post["video"]
    if post.get("trial"):
        # 파일럿(시험 릴스): 팔로워 아닌 사람에게 먼저 보임. MANUAL=앱에서 직접 공개, SS_PERFORMANCE=반응 좋으면 자동 공개
        params["trial_params"] = json.dumps({"graduation_strategy": post["trial"]})
        params.pop("share_to_feed")
    if post.get("ai"):
        params["is_ai_generated"] = "true"
    c = call("POST", f"{IG}/media", **params)["id"]
    if post.get("file"):
        upload_file(c, post["file"])
    print(f"  릴스 만듦 (파일럿: {post.get('trial') or '아님'}, AI 표시: {bool(post.get('ai'))}) → 처리 기다리는 중", flush=True)
    wait_ready(c, "릴스")
    print("  릴스 준비 끝", flush=True)
    return c


def build(post):
    """그림·영상 하나씩 묶음 안 조각을 만들고, 캐러셀 묶음을 만든다(게시는 안 함)."""
    if post.get("kind") == "REELS":
        return build_reel(post)
    children = []
    for i, it in enumerate(post["items"], 1):
        if it["type"] == "IMAGE":
            c = call("POST", f"{IG}/media", image_url=it["url"], is_carousel_item="true")["id"]
        else:
            c = call("POST", f"{IG}/media", media_type="VIDEO", video_url=it["url"], is_carousel_item="true")["id"]
        print(f"  조각 {i} ({it['type']}) 만듦 → 처리 기다리는 중", flush=True)
        wait_ready(c, f"조각 {i}")
        print(f"  조각 {i} 준비 끝", flush=True)
        children.append(c)
    params = dict(media_type="CAROUSEL", children=",".join(children), caption=post.get("caption", ""))
    if post.get("ai", False):
        params["is_ai_generated"] = "true"  # 'AI 정보' 표시 (캐러셀 묶음에만, "ai": true 일 때만)
    parent = call("POST", f"{IG}/media", **params)["id"]
    wait_ready(parent, "캐러셀 묶음")
    print(f"  캐러셀 묶음 준비 끝 (AI 표시: {params.get('is_ai_generated', 'false')})", flush=True)
    return parent


def publish(parent):
    mid = call("POST", f"{IG}/media_publish", creation_id=parent)["id"]
    link = call("GET", mid, fields="permalink").get("permalink", "")
    return mid, link


def run_one(path, dry):
    post = json.load(open(path, encoding="utf-8"))
    print(f"[{os.path.basename(path)}] {post.get('time', '')} / {post.get('kind', 'CAROUSEL')}", flush=True)
    use_account(post)
    parent = build(post)
    if dry:
        print("  시험 모드라 게시하지 않음. 여기까지 되면 실제 게시도 됨.")
        return
    mid, link = publish(parent)
    print(f"  게시 완료: {link}")
    post["published"] = {"id": mid, "link": link, "at": datetime.datetime.now(KST).isoformat()}
    os.makedirs("done", exist_ok=True)
    json.dump(post, open(os.path.join("done", os.path.basename(path)), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.remove(path)


def run_due():
    now = datetime.datetime.now(KST)
    failed = []
    for path in sorted(glob.glob("queue/*.json")):
        post = json.load(open(path, encoding="utf-8"))
        t = datetime.datetime.fromisoformat(post["time"])
        # 깃허브 실행이 늦게 시작할 수 있어 60분 일찍부터 준비(준비 뒤 정각까지 기다림), 시간이 지난 것은 3시간까지 바로 올림
        if t - datetime.timedelta(minutes=60) <= now <= t + datetime.timedelta(hours=3):
            print(f"[대상] {path} 예정 {t:%m-%d %H:%M}", flush=True)
            # 한 계정 글이 실패해도 같은 시간의 다른 계정 글은 올림(실패한 글은 queue에 남아 다음 실행에 다시)
            try:
                use_account(post)
                post_parent = build(post)
            except SystemExit as e:
                print(e, flush=True)
                failed.append(path)
                continue
            wait = (t - datetime.datetime.now(KST)).total_seconds()
            if wait > 0:
                print(f"  예정 시간까지 {int(wait)}초 기다림", flush=True)
                time.sleep(wait)
            try:
                mid, link = publish(post_parent)
            except SystemExit as e:
                print(e, flush=True)
                failed.append(path)
                continue
            print(f"  게시 완료: {link}")
            post["published"] = {"id": mid, "link": link, "at": datetime.datetime.now(KST).isoformat()}
            os.makedirs("done", exist_ok=True)
            json.dump(post, open(os.path.join("done", os.path.basename(path)), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            os.remove(path)
    if failed:
        raise SystemExit(f"[오류] 못 올린 글 {len(failed)}개: {', '.join(failed)}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("post", nargs="?")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--due", action="store_true")
    ap.add_argument("--accounts", action="store_true")
    a = ap.parse_args()
    if not TOKEN or not IG:
        raise SystemExit("[오류] IG_TOKEN / IG_USER_ID 가 비어 있음 (깃허브 Settings > Secrets 에 넣기)")
    if a.accounts:
        toks = [("IG_TOKEN(기본)", TOKEN_MAIN)] + [(f"{e}(@{n})", os.environ.get(e, "").strip()) for n, e in ACCOUNT_TOKENS.items()]
        for label, tok in toks:
            if not tok:
                print(f"[{label}] 비어 있음")
                continue
            set_token(tok)
            me = me_info()
            ig = me.get("instagram_business_account") or {}
            kind = "페이지 토큰" if ig or "instagram_business_account" in me else "사용자 토큰(또는 확인 못 함)"
            print(f"[{label}] 토큰 주인: {me.get('name', me.get('error', '?'))} / {kind}"
                  + (f" → 연결된 인스타 @{ig.get('username')} ({ig.get('id')})" if ig else ""))
            rows = list_accounts()
            print(f"  이 토큰으로 볼 수 있는 페이스북 페이지 {len(rows)}개")
            for page, user, iid in rows:
                print(f"  페이지 '{page}' → 인스타 {('@' + user + ' (' + iid + ')') if user else '연결 안 됨'}")
        # 토큰마다 두 계정을 직접 열어 봄(게시 안 함)
        for label, tok in toks:
            if not tok:
                continue
            set_token(tok)
            for n, iid in [("healthpick_note", IG_MAIN)] + list(ACCOUNT_IDS.items()):
                print(f"[직접 확인] {label} → @{n}: {'열림' if can_use(iid) == n else '안 열림'}", flush=True)
        set_token(TOKEN_MAIN)
        for n, e in ACCOUNT_TOKENS.items():
            if n in ACCOUNT_IDS:
                continue
            iid = discover(n)
            print(f"[@{n}] 프로페셔널 계정 찾기: {('찾음 (' + iid + ')') if iid else '못 찾음(개인 계정이거나 아이디가 다름)'}")
            if iid:
                tok = os.environ.get(e, "").strip()
                for label, t in [("IG_TOKEN(기본)", TOKEN_MAIN)] + ([(e, tok)] if tok else []):
                    set_token(t)
                    ok = can_use(iid) == n
                    print(f"  {label}로 이 계정 다루기: {'가능 → 게시 가능' if ok else '안 됨'}")
                set_token(TOKEN_MAIN)
    elif a.due:
        run_due()
    else:
        run_one(a.post, a.dry_run)
