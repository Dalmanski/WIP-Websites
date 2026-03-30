from flask import Flask, jsonify, render_template_string, request
import requests
import base64
import binascii
import time
from urllib.parse import unquote_plus
from functools import lru_cache

app = Flask(__name__)

BASE_URL = "https://www.boomlings.com/database"
COMMON_SECRET = "Wmfd2893gb7"
GAME_VERSION = 21
BINARY_VERSION = 35
GDW = 0
COMMENTS_PAGE_SIZE = 10
LEVELS_PAGE_SIZE = 10

SESSION = requests.Session()


def post_gd(url, payload, timeout=30, retries=3):
    last_error = None
    headers = {
        "User-Agent": "",
        "Content-Type": "application/x-www-form-urlencoded",
    }

    for attempt in range(retries):
        try:
            response = SESSION.post(url, data=payload, headers=headers, timeout=timeout)
            if response.status_code == 429:
                retry_after = response.headers.get("Retry-After")
                if retry_after is not None:
                    try:
                        sleep_for = max(1, int(float(retry_after)))
                    except ValueError:
                        sleep_for = 1
                else:
                    sleep_for = 2 ** attempt
                time.sleep(sleep_for)
                last_error = requests.HTTPError(
                    f"429 Client Error: Too Many Requests for url: {url}"
                )
                continue

            response.raise_for_status()
            return response

        except Exception as e:
            last_error = e
            if attempt < retries - 1:
                time.sleep(2 ** attempt)
            else:
                raise last_error

    raise last_error


def split_robtop_pairs(blob: str) -> dict:
    parts = blob.split(":")
    data = {}
    for i in range(0, len(parts) - 1, 2):
        data[parts[i]] = parts[i + 1]
    return data


def parse_key_value_blob(blob: str, separator: str = "~") -> dict:
    parts = blob.split(separator)
    data = {}
    for i in range(0, len(parts) - 1, 2):
        data[parts[i]] = parts[i + 1]
    return data


def decode_gd_text(text: str) -> str:
    if not text:
        return ""
    s = unquote_plus(str(text).strip())
    if not s:
        return ""
    candidate = s.replace("-", "+").replace("_", "/")
    candidate += "=" * (-len(candidate) % 4)
    try:
        decoded = base64.b64decode(candidate, validate=False)
        out = decoded.decode("utf-8", "ignore").strip()
        if out:
            return out
    except (binascii.Error, ValueError, UnicodeDecodeError):
        pass
    return s


def parse_comment_entry(entry: str):
    if ":" in entry:
        comment_blob, user_blob = entry.split(":", 1)
    else:
        comment_blob, user_blob = entry, ""

    comment = parse_key_value_blob(comment_blob, "~")
    user = parse_key_value_blob(user_blob, "~")

    return {
        "messageID": comment.get("6", ""),
        "userID": comment.get("3", ""),
        "accountID": comment.get("8", ""),
        "author": user.get("1", ""),
        "iconID": user.get("9", ""),
        "iconType": user.get("14", ""),
        "special": user.get("15", ""),
        "authorAccountID": user.get("16", ""),
        "likes": comment.get("4", ""),
        "dislikes": comment.get("5", ""),
        "age": comment.get("9", ""),
        "percent": comment.get("10", ""),
        "spam": comment.get("7", ""),
        "comment": decode_gd_text(comment.get("2", "")),
        "rawComment": comment,
        "rawUser": user,
    }


def parse_level_comments_response(text: str):
    text = (text or "").strip()
    if not text or text == "-1":
        return [], {"total": 0, "offset": 0, "amount": COMMENTS_PAGE_SIZE}

    comment_part = text
    meta_part = ""

    if "#" in text:
        comment_part, meta_part = text.split("#", 1)

    comments = []
    for item in [x for x in comment_part.split("|") if x]:
        comments.append(parse_comment_entry(item))

    meta = {"total": len(comments), "offset": 0, "amount": COMMENTS_PAGE_SIZE}
    if meta_part:
        bits = meta_part.split(":")
        if len(bits) >= 3:
            try:
                meta["total"] = int(bits[0])
            except ValueError:
                pass
            try:
                meta["offset"] = int(bits[1])
            except ValueError:
                pass
            try:
                meta["amount"] = int(bits[2])
            except ValueError:
                pass

    return comments, meta


def parse_level_blob(level: dict):
    return {
        "levelID": level.get("1", ""),
        "levelName": level.get("2", ""),
        "description": decode_gd_text(level.get("3", "")),
        "levelVersion": level.get("5", ""),
        "userID": level.get("6", ""),
        "setCompletes": level.get("11", ""),
        "difficultyDenominator": level.get("8", ""),
        "difficulty": level.get("9", ""),
        "downloads": level.get("10", ""),
        "audioTrack": level.get("12", ""),
        "gameVersion": level.get("13", ""),
        "likes": level.get("14", ""),
        "length": level.get("15", ""),
        "dislikes": level.get("16", ""),
        "demon": level.get("17", ""),
        "stars": level.get("18", ""),
        "featured": level.get("19", ""),
        "auto": level.get("25", ""),
        "copiedID": level.get("30", ""),
        "twoPlayer": level.get("31", ""),
        "songID": level.get("35", ""),
        "coins": level.get("37", ""),
        "verifiedCoins": level.get("38", ""),
        "starsRequested": level.get("39", ""),
        "epic": level.get("42", ""),
        "demonDifficulty": level.get("43", ""),
        "isGauntlet": level.get("44", ""),
        "objects": level.get("45", ""),
        "editorTime": level.get("46", ""),
        "editorTimeCopies": level.get("47", ""),
        "original": level.get("30", ""),
    }


@lru_cache(maxsize=4096)
def fetch_level_comments_page(level_id: str, page: int = 0):
    url = f"{BASE_URL}/getGJComments21.php"
    payload = {
        "levelID": str(level_id),
        "page": int(page),
        "secret": COMMON_SECRET,
        "binaryVersion": BINARY_VERSION,
        "gdw": GDW,
        "mode": 0,
        "total": 0,
    }
    response = post_gd(url, payload)
    comments, page_info = parse_level_comments_response(response.text)
    return comments, page_info


@lru_cache(maxsize=4096)
def get_level_comment_count(level_id: str) -> int:
    try:
        _, meta = fetch_level_comments_page(level_id, 0)
        return max(int(meta.get("total", 0) or 0), 0)
    except Exception:
        return 0


@lru_cache(maxsize=1024)
def get_user_by_username(username: str):
    url = f"{BASE_URL}/getGJUsers20.php"
    payload = {
        "secret": COMMON_SECRET,
        "gameVersion": GAME_VERSION,
        "binaryVersion": BINARY_VERSION,
        "gdw": GDW,
        "str": username,
        "page": 0,
        "total": 0,
    }

    response = post_gd(url, payload)
    text = response.text.strip()
    if not text or text == "-1":
        return None

    first_part = text.split("#", 1)[0]
    user = split_robtop_pairs(first_part)

    account_id = user.get("16", "")
    rank = user.get("6", "")

    if (not rank or rank == "0") and account_id:
        try:
            info_url = f"{BASE_URL}/getGJUserInfo20.php"
            info_payload = {
                "secret": COMMON_SECRET,
                "targetAccountID": account_id,
                "gameVersion": 22,
                "binaryVersion": BINARY_VERSION,
                "gdw": GDW,
            }
            info_response = post_gd(info_url, info_payload)
            info_text = info_response.text.strip()
            if info_text and info_text != "-1":
                info_user = split_robtop_pairs(info_text.split("#", 1)[0])
                rank = info_user.get("30", rank)
        except Exception:
            pass

    return {
        "username": user.get("1", ""),
        "userID": user.get("2", ""),
        "stars": user.get("3", ""),
        "demons": user.get("4", ""),
        "globalRank": rank,
        "creatorPoints": user.get("8", ""),
        "accountID": account_id,
        "userCoins": user.get("17", ""),
        "secretCoins": user.get("13", ""),
        "diamonds": user.get("46", ""),
        "moons": user.get("52", ""),
        "raw": user,
    }


@lru_cache(maxsize=256)
def get_levels_page_by_user_id_raw(user_id: str, page: int = 0):
    url = f"{BASE_URL}/getGJLevels21.php"
    payload = {
        "secret": COMMON_SECRET,
        "gameVersion": GAME_VERSION,
        "binaryVersion": BINARY_VERSION,
        "gdw": GDW,
        "type": 5,
        "str": str(user_id),
        "page": int(page),
        "total": 0,
    }

    response = post_gd(url, payload)
    text = response.text.strip()
    if not text or text == "-1":
        return [], {"hasMore": False, "page": page}

    first_part = text.split("#", 1)[0].strip()
    if not first_part:
        return [], {"hasMore": False, "page": page}

    level_blobs = [x for x in first_part.split("|") if x]
    levels = []
    for idx, blob in enumerate(level_blobs):
        level = split_robtop_pairs(blob)
        parsed = parse_level_blob(level)
        parsed["commentsCount"] = "?"
        parsed["commentsLoaded"] = False
        parsed["originalIndex"] = page * LEVELS_PAGE_SIZE + idx
        levels.append(parsed)

    has_more = len(level_blobs) == LEVELS_PAGE_SIZE
    return levels, {"hasMore": has_more, "page": page}


@lru_cache(maxsize=256)
def get_all_levels_by_user_id(user_id: str):
    all_levels = []
    page = 0

    while True:
        levels, meta = get_levels_page_by_user_id_raw(user_id, page)
        if not levels:
            break
        all_levels.extend(levels)
        if not meta.get("hasMore", False):
            break
        page += 1

    for idx, level in enumerate(all_levels):
        level["originalIndex"] = idx
        level["commentsCount"] = "?"
        level["commentsLoaded"] = False

    return all_levels


HTML = """
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Geometry Dash Info</title>
  <link rel="preconnect" href="https://cdnjs.cloudflare.com">
  <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.0/css/all.min.css">
  <style>
    :root{
      --bg:#0b0f17;
      --panel:#121826;
      --line:rgba(255,255,255,.09);
      --text:#eaf0ff;
      --muted:#94a4c7;
      --accent:#6ea8ff;
      --accent2:#8b5cf6;
      --good:#22c55e;
      --warn:#f59e0b;
      --bad:#ef4444;
      --shadow:0 18px 50px rgba(0,0,0,.35);
      --radius:24px;
      --star:#facc15;
    }

    *{box-sizing:border-box}
    body{
      margin:0;
      font-family:Inter,Segoe UI,Arial,sans-serif;
      color:var(--text);
      background:
        radial-gradient(circle at top left, rgba(110,168,255,.18), transparent 28%),
        radial-gradient(circle at top right, rgba(139,92,246,.18), transparent 30%),
        linear-gradient(180deg, #090d14 0%, var(--bg) 100%);
      min-height:100vh;
    }

    .wrap{
      max-width:1500px;
      margin:0 auto;
      padding:28px 18px 40px;
    }

    .topbar{
      display:flex;
      gap:12px;
      flex-wrap:wrap;
      align-items:center;
      margin-bottom:18px;
    }

    .brand{
      font-size:28px;
      font-weight:900;
      letter-spacing:.3px;
    }

    .search{
      margin-left:auto;
      display:flex;
      gap:10px;
      align-items:center;
      background:rgba(255,255,255,.04);
      border:1px solid var(--line);
      padding:10px;
      border-radius:18px;
      backdrop-filter:blur(10px);
      box-shadow:var(--shadow);
    }

    .search input{
      width:min(340px, 60vw);
      border:0;
      outline:none;
      color:var(--text);
      background:transparent;
      font-size:15px;
    }

    .search button{
      border:0;
      background:linear-gradient(135deg, var(--accent), var(--accent2));
      color:white;
      padding:12px 18px;
      border-radius:14px;
      font-weight:800;
      cursor:pointer;
    }

    .search button:disabled{
      opacity:.7;
      cursor:not-allowed;
    }

    .hero{
      background:linear-gradient(180deg, rgba(255,255,255,.06), rgba(255,255,255,.03));
      border:1px solid var(--line);
      border-radius:var(--radius);
      padding:18px;
      box-shadow:var(--shadow);
      margin-bottom:22px;
      overflow:hidden;
      position:relative;
      width:100%;
    }

    .hero-grid{
      display:grid;
      grid-template-columns:.88fr 1.12fr;
      gap:18px;
      align-items:stretch;
      width:100%;
    }

    .hero-main,
    .hero-side{
      background:rgba(18,24,38,.78);
      border:1px solid var(--line);
      border-radius:22px;
      padding:20px;
      min-width:0;
      height:100%;
    }

    .hero-main{
      display:flex;
      flex-direction:column;
      gap:16px;
    }

    .hero-main-top{
      display:grid;
      grid-template-columns:minmax(0,1fr) 150px;
      gap:12px;
      align-items:start;
    }

    .hero-label{
      display:flex;
      align-items:center;
      gap:10px;
      color:var(--muted);
      font-size:13px;
      text-transform:uppercase;
      letter-spacing:.14em;
      margin-bottom:10px;
    }

    .hero-label i{
      font-size:12px;
      flex:0 0 auto;
    }

    .username-wrap{
      min-width:0;
    }

    .username{
      font-size:34px;
      font-weight:950;
      line-height:1.05;
      margin-bottom:10px;
      word-break:break-word;
    }

    .sub{
      color:var(--muted);
      font-size:14px;
      line-height:1.6;
      margin-bottom:0;
    }

    .status-inline{
      text-align:right;
      align-self:start;
      font-size:13px;
      font-weight:900;
      color:var(--muted);
      padding-top:4px;
      white-space:nowrap;
      overflow:hidden;
      text-overflow:ellipsis;
    }

    .hero-meta{
      display:grid;
      grid-template-columns:repeat(3, minmax(0, 1fr));
      gap:12px;
    }

    .hero-item{
      background:rgba(255,255,255,.04);
      border:1px solid var(--line);
      border-radius:18px;
      padding:14px;
      min-height:78px;
      display:flex;
      flex-direction:column;
      justify-content:space-between;
    }

    .hero-item .k{
      color:var(--muted);
      font-size:12px;
      text-transform:uppercase;
      letter-spacing:.12em;
      display:flex;
      align-items:center;
      gap:10px;
    }

    .hero-item .k i{
      flex:0 0 auto;
    }

    .hero-item .v{
      font-size:18px;
      font-weight:900;
      word-break:break-word;
      cursor:pointer;
      user-select:none;
    }

    .achievement-grid{
      display:grid;
      grid-template-columns:repeat(4, minmax(0, 1fr));
      gap:10px;
    }

    .achievement-card{
      background:rgba(255,255,255,.04);
      border:1px solid var(--line);
      border-radius:18px;
      padding:12px;
      min-height:78px;
      display:flex;
      flex-direction:column;
      justify-content:space-between;
    }

    .achievement-card .k{
      color:var(--muted);
      font-size:11px;
      text-transform:uppercase;
      letter-spacing:.12em;
      display:flex;
      align-items:center;
      gap:8px;
    }

    .achievement-card .k i{
      flex:0 0 auto;
    }

    .achievement-card .v{
      font-size:16px;
      font-weight:900;
      word-break:break-word;
    }

    .section-head{
      display:flex;
      align-items:center;
      justify-content:space-between;
      gap:12px;
      margin:6px 2px 14px;
      flex-wrap:wrap;
    }

    .section-head h2{
      margin:0;
      font-size:22px;
      display:flex;
      align-items:baseline;
      gap:10px;
      flex-wrap:wrap;
    }

    .levels-count-inline{
      color:var(--muted);
      font-size:14px;
      font-weight:800;
      white-space:nowrap;
    }

    .levels-controls{
      display:flex;
      align-items:center;
      gap:10px;
      flex-wrap:wrap;
    }

    .feature-btn{
      border:1px solid var(--line);
      background:rgba(255,255,255,.05);
      color:var(--text);
      border-radius:999px;
      padding:10px 14px 10px 16px;
      min-height:44px;
      font-weight:900;
      cursor:pointer;
      display:flex;
      align-items:center;
      gap:10px;
      box-shadow:0 10px 24px rgba(0,0,0,.18);
    }

    .feature-btn .feature-track{
      width:38px;
      height:22px;
      border-radius:999px;
      background:rgba(255,255,255,.12);
      border:1px solid rgba(255,255,255,.10);
      position:relative;
      flex:0 0 auto;
      transition:background .18s ease, border-color .18s ease;
    }

    .feature-btn .feature-knob{
      width:16px;
      height:16px;
      border-radius:50%;
      background:#fff;
      position:absolute;
      top:50%;
      left:2px;
      transform:translateY(-50%);
      transition:left .18s ease, background .18s ease;
    }

    .feature-btn.active{
      background:rgba(34,197,94,.16);
      border-color:rgba(34,197,94,.28);
      color:#dffde8;
    }

    .feature-btn.active .feature-track{
      background:rgba(34,197,94,.35);
      border-color:rgba(34,197,94,.35);
    }

    .feature-btn.active .feature-knob{
      left:20px;
      background:#ffffff;
    }

    .sort-wrap{
      position:relative;
      display:inline-flex;
      align-items:center;
    }

    .sort-select{
      border:1px solid var(--line);
      background:#121826;
      color:#ffffff;
      border-radius:14px;
      padding:10px 40px 10px 12px;
      font-weight:800;
      min-width:150px;
      outline:none;
      appearance:none;
      -webkit-appearance:none;
      -moz-appearance:none;
    }

    .sort-select option{
      background:#121826;
      color:#ffffff;
    }

    .sort-select-icon{
      position:absolute;
      right:14px;
      top:50%;
      transform:translateY(-50%);
      pointer-events:none;
      color:#ffffff;
      font-size:13px;
      opacity:.9;
    }

    .sort-dir-btn{
      width:44px;
      height:44px;
      border:1px solid var(--line);
      background:rgba(255,255,255,.05);
      color:var(--text);
      border-radius:14px;
      font-weight:800;
      cursor:pointer;
      display:grid;
      place-items:center;
    }

    .grid{
      display:grid;
      grid-template-columns:repeat(auto-fill, minmax(300px, 1fr));
      gap:16px;
    }

    .card{
      background:linear-gradient(180deg, rgba(255,255,255,.06), rgba(255,255,255,.03));
      border:1px solid var(--line);
      border-radius:22px;
      padding:16px;
      box-shadow:var(--shadow);
      overflow:hidden;
      cursor:default;
      transition:transform .18s ease, border-color .18s ease, box-shadow .18s ease, background .18s ease;
    }

    .card.clickable{
      cursor:pointer;
    }

    .card.clickable:hover{
      transform:translateY(-3px);
      border-color:rgba(110,168,255,.32);
      box-shadow:0 24px 64px rgba(0,0,0,.46), 0 0 0 1px rgba(110,168,255,.06);
      background:linear-gradient(180deg, rgba(255,255,255,.09), rgba(255,255,255,.04));
    }

    .card.starred{
      border-color:rgba(250,204,21,.38);
      background:linear-gradient(180deg, rgba(250,204,21,.10), rgba(255,255,255,.03));
      box-shadow:0 18px 50px rgba(0,0,0,.35), 0 0 0 1px rgba(250,204,21,.08), 0 0 36px rgba(250,204,21,.10);
    }

    .card.clickable.starred:hover{
      border-color:rgba(250,204,21,.48);
      box-shadow:0 24px 64px rgba(0,0,0,.46), 0 0 0 1px rgba(250,204,21,.10), 0 0 42px rgba(250,204,21,.14);
    }

    .level-number{
      display:inline-flex;
      align-items:center;
      justify-content:center;
      min-width:42px;
      height:26px;
      padding:0 10px;
      margin:0 0 12px 0;
      border-radius:999px;
      border:1px solid rgba(255,255,255,.12);
      background:rgba(255,255,255,.08);
      color:#fff;
      font-size:12px;
      font-weight:900;
      letter-spacing:.02em;
    }

    .card-head{
      display:flex;
      gap:12px;
      justify-content:space-between;
      align-items:flex-start;
      margin-bottom:12px;
    }

    .card-title-wrap{
      min-width:0;
      flex:1 1 auto;
    }

    .level-name{
      margin:0;
      font-size:18px;
      font-weight:900;
      line-height:1.2;
      word-break:break-word;
    }

    .level-id{
      margin-top:6px;
      color:var(--muted);
      font-size:13px;
      user-select:none;
      word-break:break-word;
    }

    .difficulty-badge{
      display:flex;
      align-items:center;
      gap:6px;
      flex:0 0 auto;
      border:1px solid rgba(250,204,21,.25);
      background:rgba(250,204,21,.12);
      color:#fde68a;
      border-radius:999px;
      padding:7px 10px;
      font-size:13px;
      font-weight:900;
      line-height:1;
      box-shadow:0 10px 24px rgba(0,0,0,.15);
      white-space:nowrap;
    }

    .difficulty-badge i{
      color:#facc15;
      font-size:12px;
    }

    .details-row{
      display:grid;
      grid-template-columns:repeat(4, minmax(0, 1fr));
      gap:8px;
      margin-bottom:12px;
    }

    .detail-box{
      border:1px solid var(--line);
      background:rgba(255,255,255,.04);
      color:var(--text);
      min-height:52px;
      border-radius:14px;
      display:flex;
      align-items:center;
      justify-content:center;
      gap:8px;
      padding:8px 10px;
      user-select:none;
      cursor:default;
    }

    .detail-box i{
      font-size:15px;
      flex:0 0 auto;
    }

    .detail-box span{
      font-size:14px;
      font-weight:800;
      line-height:1;
    }

    .detail-box.good{color:#bbf7d0}
    .detail-box.warn{color:#fde68a}
    .detail-box.bad{color:#fecaca}
    .detail-box.info{color:#cfe1ff}

    .description{
      margin-top:10px;
      padding:12px 14px;
      border-radius:18px;
      background:rgba(255,255,255,.03);
      border:1px solid var(--line);
      color:var(--text);
      font-size:14px;
      line-height:1.55;
      white-space:pre-wrap;
      word-break:break-word;
    }

    .chip-row{
      display:flex;
      flex-wrap:wrap;
      gap:8px;
      margin-top:12px;
    }

    .chip{
      padding:6px 10px;
      border-radius:999px;
      font-size:12px;
      font-weight:800;
      background:rgba(255,255,255,.06);
      border:1px solid var(--line);
      color:var(--text);
    }

    .chip.good{background:rgba(34,197,94,.14); border-color:rgba(34,197,94,.2); color:#bff2cf}
    .chip.warn{background:rgba(245,158,11,.14); border-color:rgba(245,158,11,.2); color:#ffe1ae}
    .chip.bad{background:rgba(239,68,68,.14); border-color:rgba(239,68,68,.2); color:#ffb7b7}

    .status{
      margin:16px 2px 0;
      color:var(--muted);
      min-height:24px;
      font-size:14px;
    }

    .empty{
      background:rgba(255,255,255,.04);
      border:1px dashed rgba(255,255,255,.18);
      border-radius:22px;
      padding:30px;
      color:var(--muted);
      text-align:center;
      grid-column:1/-1;
    }

    .modal{
      position:fixed;
      inset:0;
      background:rgba(0,0,0,.62);
      display:none;
      align-items:center;
      justify-content:center;
      padding:18px;
      z-index:1000;
    }

    .modal.open{
      display:flex;
    }

    .modal-card{
      width:min(1120px, 100%);
      max-height:min(90vh, 900px);
      overflow:auto;
      background:linear-gradient(180deg, rgba(18,24,38,.98), rgba(14,19,31,.98));
      border:1px solid var(--line);
      border-radius:28px;
      box-shadow:0 30px 80px rgba(0,0,0,.55);
      padding:18px;
    }

    .modal-top{
      display:flex;
      justify-content:space-between;
      gap:14px;
      align-items:flex-start;
      margin-bottom:16px;
    }

    .modal-title{
      margin:0;
      font-size:24px;
      font-weight:950;
      line-height:1.15;
      word-break:break-word;
    }

    .modal-sub{
      margin-top:6px;
      color:var(--muted);
      font-size:14px;
    }

    .close-modal{
      width:44px;
      height:44px;
      border-radius:14px;
      border:1px solid var(--line);
      background:rgba(255,255,255,.05);
      color:var(--text);
      cursor:pointer;
      font-size:18px;
      flex:0 0 auto;
    }

    .modal-layout{
      display:grid;
      grid-template-columns:1fr 1fr;
      gap:16px;
    }

    .modal-box{
      background:rgba(255,255,255,.04);
      border:1px solid var(--line);
      border-radius:22px;
      padding:16px;
    }

    .modal-box h3{
      margin:0 0 14px;
      font-size:18px;
      display:flex;
      align-items:center;
      gap:8px;
    }

    .modal-grid{
      display:grid;
      grid-template-columns:repeat(3, minmax(0, 1fr));
      gap:10px;
    }

    .modal-item{
      background:rgba(255,255,255,.04);
      border:1px solid var(--line);
      border-radius:14px;
      padding:10px 12px;
      min-height:64px;
    }

    .modal-item .k{
      display:block;
      color:var(--muted);
      font-size:11px;
      text-transform:uppercase;
      letter-spacing:.12em;
      margin-bottom:6px;
    }

    .modal-item .v{
      display:block;
      font-size:14px;
      font-weight:800;
      word-break:break-word;
      cursor:pointer;
      user-select:none;
    }

    .modal-chips{
      display:flex;
      flex-wrap:wrap;
      gap:8px;
      margin-top:14px;
    }

    .comments-head{
      display:flex;
      align-items:center;
      justify-content:space-between;
      gap:12px;
      margin-bottom:12px;
      flex-wrap:wrap;
    }

    .comments-summary{
      color:var(--muted);
      font-size:13px;
      line-height:1.45;
    }

    .comment-controls{
      display:flex;
      align-items:center;
      gap:10px;
    }

    .comment-btn{
      border:1px solid var(--line);
      background:rgba(255,255,255,.05);
      color:var(--text);
      border-radius:14px;
      padding:10px 14px;
      font-weight:800;
      cursor:pointer;
      min-width:44px;
      display:grid;
      place-items:center;
    }

    .comment-btn:disabled{
      opacity:.5;
      cursor:not-allowed;
    }

    .comment-page{
      color:var(--muted);
      font-size:13px;
      min-width:84px;
      text-align:center;
    }

    .comments-list{
      display:flex;
      flex-direction:column;
      gap:12px;
    }

    .comment-card{
      background:rgba(255,255,255,.04);
      border:1px solid var(--line);
      border-radius:18px;
      padding:14px;
    }

    .comment-top{
      display:flex;
      justify-content:space-between;
      gap:10px;
      margin-bottom:8px;
      flex-wrap:wrap;
    }

    .comment-author{
      font-weight:900;
      font-size:15px;
    }

    .comment-meta{
      color:var(--muted);
      font-size:12px;
      display:flex;
      gap:10px;
      flex-wrap:wrap;
    }

    .comment-body{
      white-space:pre-wrap;
      word-break:break-word;
      line-height:1.55;
      font-size:14px;
      color:var(--text);
    }

    .comments-empty{
      color:var(--muted);
      padding:12px 2px;
      font-size:14px;
    }

    .comments-loading{
      color:var(--muted);
      padding:12px 2px;
      font-size:14px;
    }

    @media (max-width: 980px){
      .hero-grid{grid-template-columns:1fr}
      .hero-main-top{grid-template-columns:1fr}
      .modal-layout{grid-template-columns:1fr}
      .modal-grid{grid-template-columns:repeat(2, minmax(0, 1fr))}
    }

    @media (max-width: 840px){
      .search{width:100%; margin-left:0}
      .search input{width:100%}
      .hero-meta{grid-template-columns:repeat(2, minmax(0, 1fr))}
      .achievement-grid{grid-template-columns:repeat(2, minmax(0, 1fr))}
    }

    @media (max-width: 560px){
      .username{font-size:28px}
      .hero-meta{grid-template-columns:1fr}
      .achievement-grid{grid-template-columns:1fr}
      .details-row{grid-template-columns:repeat(2, minmax(0, 1fr))}
      .modal-grid{grid-template-columns:1fr}
      .grid{grid-template-columns:1fr}
      .comment-controls{width:100%; justify-content:space-between}
      .levels-controls{width:100%}
      .sort-select{flex:1}
    }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="topbar">
      <div class="brand">Geometry Dash Info</div>
      <div class="search">
        <input id="usernameInput" type="text" value="XXDalmanskiXX" placeholder="Enter username">
        <button id="loadBtn" onclick="loadData()">Load</button>
      </div>
    </div>

    <div class="hero">
      <div class="hero-grid">
        <div class="hero-main">
          <div class="hero-main-top">
            <div class="username-wrap">
              <div class="hero-label"><i class="fa-solid fa-user"></i><span>Username Info</span></div>
              <div class="username" id="displayUsername">—</div>
              <div class="sub" id="displaySub">Enter a username and load the data.</div>
            </div>
            <div class="status-inline" id="displayStatus">Idle</div>
          </div>

          <div class="hero-meta">
            <div class="hero-item">
              <div class="k"><i class="fa-solid fa-id-card"></i><span>User ID</span></div>
              <div class="v copyable" id="displayUserID">—</div>
            </div>
            <div class="hero-item">
              <div class="k"><i class="fa-solid fa-address-card"></i><span>Account ID</span></div>
              <div class="v copyable" id="displayAccountID">—</div>
            </div>
            <div class="hero-item">
              <div class="k"><i class="fa-solid fa-ranking-star"></i><span>Global Rank</span></div>
              <div class="v" id="displayRank">—</div>
            </div>
          </div>
        </div>

        <div class="hero-side">
          <div class="hero-label"><i class="fa-solid fa-bolt"></i><span>Quick Info</span></div>
          <div class="achievement-grid" id="achievementGrid"></div>
        </div>
      </div>
    </div>

    <div class="section-head">
      <h2>Levels <span class="levels-count-inline" id="levelsCountText">0 levels</span></h2>
      <div class="levels-controls">
        <button class="feature-btn" id="featureBtn" onclick="toggleFeatureFilter()">
          <span>Feature</span>
          <span class="feature-track"><span class="feature-knob"></span></span>
        </button>
        <div class="sort-wrap">
          <select class="sort-select" id="sortSelect" onchange="changeSort()">
            <option value="all">All</option>
            <option value="views">Views</option>
            <option value="likes">Likes</option>
            <option value="comments">Comments</option>
            <option value="stars">Stars</option>
            <option value="coins">Coins</option>
            <option value="length">Length</option>
            <option value="demon">Demon</option>
            <option value="featured">Featured</option>
            <option value="epic">Epic</option>
            <option value="downloads">Downloads</option>
          </select>
          <i class="fa-solid fa-chevron-down sort-select-icon"></i>
        </div>
        <button class="sort-dir-btn" id="sortDirBtn" onclick="toggleSortDir()">
          <i class="fa-solid fa-arrow-down-wide-short" id="sortDirIcon"></i>
        </button>
      </div>
    </div>

    <div class="grid" id="levelsGrid">
      <div class="empty">No data loaded yet.</div>
    </div>

    <div class="status" id="statusText"></div>
  </div>

  <div class="modal" id="levelModal">
    <div class="modal-card">
      <div class="modal-top">
        <div>
          <h2 class="modal-title" id="modalTitle">Level</h2>
          <div class="modal-sub" id="modalSub">All details for this level</div>
        </div>
        <button class="close-modal" onclick="closeModal()"><i class="fa-solid fa-xmark"></i></button>
      </div>

      <div class="modal-layout">
        <div class="modal-box">
          <h3><i class="fa-solid fa-circle-info"></i><span>Level Details</span></h3>
          <div class="modal-grid" id="modalGrid"></div>
          <div class="modal-chips" id="modalChips"></div>
        </div>

        <div class="modal-box">
          <div class="comments-head">
            <div>
              <h3 style="margin:0 0 6px; display:flex; align-items:center; gap:8px;"><i class="fa-solid fa-comment"></i><span>Comments</span></h3>
              <div class="comments-summary" id="modalCommentsSummary">Open a level to load the first page of comments.</div>
            </div>
            <div class="comment-controls">
              <button class="comment-btn" id="prevCommentsBtn" onclick="changeCommentsPage(-1)"><i class="fa-solid fa-arrow-left"></i></button>
              <div class="comment-page" id="modalCommentsPage">Page 1</div>
              <button class="comment-btn" id="nextCommentsBtn" onclick="changeCommentsPage(1)"><i class="fa-solid fa-arrow-right"></i></button>
            </div>
          </div>
          <div class="comments-loading" id="modalCommentsState">Tap next or prev after loading the first page.</div>
          <div class="comments-list" id="modalComments"></div>
        </div>
      </div>
    </div>
  </div>

  <script>
    const usernameInput = document.getElementById("usernameInput");
    const loadBtn = document.getElementById("loadBtn");
    const levelsGrid = document.getElementById("levelsGrid");
    const statusText = document.getElementById("statusText");
    const displayUsername = document.getElementById("displayUsername");
    const displaySub = document.getElementById("displaySub");
    const displayStatus = document.getElementById("displayStatus");
    const displayUserID = document.getElementById("displayUserID");
    const displayAccountID = document.getElementById("displayAccountID");
    const displayRank = document.getElementById("displayRank");
    const levelsCountText = document.getElementById("levelsCountText");
    const achievementGrid = document.getElementById("achievementGrid");
    const levelModal = document.getElementById("levelModal");
    const modalTitle = document.getElementById("modalTitle");
    const modalSub = document.getElementById("modalSub");
    const modalGrid = document.getElementById("modalGrid");
    const modalChips = document.getElementById("modalChips");
    const modalComments = document.getElementById("modalComments");
    const modalCommentsState = document.getElementById("modalCommentsState");
    const modalCommentsSummary = document.getElementById("modalCommentsSummary");
    const modalCommentsPage = document.getElementById("modalCommentsPage");
    const prevCommentsBtn = document.getElementById("prevCommentsBtn");
    const nextCommentsBtn = document.getElementById("nextCommentsBtn");
    const sortSelect = document.getElementById("sortSelect");
    const sortDirIcon = document.getElementById("sortDirIcon");
    const featureBtn = document.getElementById("featureBtn");

    let currentUser = null;
    let currentLevels = [];
    let currentUserId = "";
    let currentModalLevelID = "";
    let currentCommentsPage = 0;
    let currentCommentsTotal = 0;
    let currentCommentsHasMore = false;
    let currentSort = "all";
    let currentSortDir = "desc";
    let featureOnly = false;
    let loadingCommentCountIds = new Set();

    function escapeHtml(text) {
      return String(text ?? "")
        .replaceAll("&", "&amp;")
        .replaceAll("<", "&lt;")
        .replaceAll(">", "&gt;")
        .replaceAll('"', "&quot;")
        .replaceAll("'", "&#39;");
    }

    function normalizeValue(value) {
      return value === null || value === undefined || value === "" ? "—" : value;
    }

    function setLoading(isLoading) {
      loadBtn.disabled = isLoading;
      loadBtn.textContent = isLoading ? "Loading..." : "Load";
      displayStatus.textContent = isLoading ? "Loading" : "Idle";
    }

    async function copyText(text) {
      const value = String(text ?? "").trim();
      if (!value || value === "—") return false;
      try {
        await navigator.clipboard.writeText(value);
        alert("Copied: " + value);
        return true;
      } catch (e) {
        const ta = document.createElement("textarea");
        ta.value = value;
        document.body.appendChild(ta);
        ta.select();
        const ok = document.execCommand("copy");
        document.body.removeChild(ta);
        if (ok) alert("Copied: " + value);
        return ok;
      }
    }

    function userField(user, keys, fallback = "—") {
      for (const key of keys) {
        const value = user?.[key];
        if (value !== undefined && value !== null && String(value).trim() !== "") return value;
      }
      return fallback;
    }

    function renderAchievements(user) {
      const items = [
        { label: "Stars", icon: "fa-star", value: userField(user, ["stars", "3"]) },
        { label: "Demons Beat", icon: "fa-skull", value: userField(user, ["demons", "4"]) },
        { label: "Diamonds", icon: "fa-gem", value: userField(user, ["diamonds", "46"]) },
        { label: "User Coins", icon: "fa-coins", value: userField(user, ["userCoins", "17"]) },
        { label: "Secret Coins", icon: "fa-key", value: userField(user, ["secretCoins", "13"]) },
        { label: "Creator Points", icon: "fa-wand-magic-sparkles", value: userField(user, ["creatorPoints", "8"]) },
        { label: "Moons", icon: "fa-moon", value: userField(user, ["moons", "52"]) },
        { label: "Global Rank", icon: "fa-ranking-star", value: userField(user, ["globalRank", "6", "30"]) }
      ];

      achievementGrid.innerHTML = items.map(item => `
        <div class="achievement-card">
          <div class="k"><i class="fa-solid ${item.icon}"></i><span>${escapeHtml(item.label)}</span></div>
          <div class="v">${escapeHtml(normalizeValue(item.value))}</div>
        </div>
      `).join("");
    }

    function renderUser(user) {
      currentUser = user;
      displayUsername.textContent = normalizeValue(user.username);
      displaySub.textContent = "Showing results for " + normalizeValue(user.username) + ". Tap any ID to copy it.";
      displayUserID.textContent = normalizeValue(user.userID);
      displayAccountID.textContent = normalizeValue(user.accountID);
      displayRank.textContent = normalizeValue(user.globalRank);
      renderAchievements(user);
      attachCopyHandlers();
    }

    function detailRow(level) {
      const commentValue = normalizeValue(level.commentsCount);
      return [
        { icon: "fa-download", value: level.downloads, cls: "info" },
        { icon: "fa-comment", value: commentValue, cls: "warn" },
        { icon: "fa-heart", value: level.likes, cls: "good" },
        { icon: "fa-coins", value: level.coins, cls: "info" }
      ].map(item => `
        <div class="detail-box ${item.cls}">
          <i class="fa-solid ${item.icon}"></i>
          <span>${escapeHtml(normalizeValue(item.value))}</span>
        </div>
      `).join("");
    }

    function chipRow(level) {
      const chips = [];
      if (String(level.featured) === "1") chips.push(`<span class="chip good">Featured</span>`);
      if (String(level.epic) === "1") chips.push(`<span class="chip warn">Epic</span>`);
      if (String(level.demon) === "1") chips.push(`<span class="chip bad">Demon</span>`);
      if (String(level.auto) === "1") chips.push(`<span class="chip">Auto</span>`);
      if (String(level.original) === "1") chips.push(`<span class="chip">Original</span>`);
      if (String(level.twoPlayer) === "1") chips.push(`<span class="chip">Two Player</span>`);
      if (String(level.isGauntlet) === "1") chips.push(`<span class="chip">Gauntlet</span>`);
      return chips.join("");
    }

    function levelDifficultyValue(level) {
      const stars = String(level.stars ?? "").trim();
      const diff = String(level.difficulty ?? "").trim();
      if (stars !== "" && stars !== "0") return stars;
      if (diff !== "") return diff;
      return "0";
    }

    function levelDisplayNumber(level) {
      const n = Number(level.originalIndex);
      if (Number.isFinite(n)) return n + 1;
      return 1;
    }

    function levelCard(level) {
      const isStarred = Number(level.stars || 0) > 0;
      return `
        <div class="card clickable ${isStarred ? "starred" : ""}" data-level-id="${escapeHtml(level.levelID || "")}">
          <div class="level-number">#${escapeHtml(levelDisplayNumber(level))}</div>
          <div class="card-head">
            <div class="card-title-wrap">
              <h3 class="level-name">${escapeHtml(level.levelName || "Untitled Level")}</h3>
              <div class="level-id">ID: ${escapeHtml(normalizeValue(level.levelID))}</div>
            </div>
            <div class="difficulty-badge">
              <i class="fa-solid fa-star"></i>
              <span>${escapeHtml(levelDifficultyValue(level))}</span>
            </div>
          </div>

          <div class="details-row">
            ${detailRow(level)}
          </div>

          <div class="description">${escapeHtml(normalizeValue(level.description))}</div>

          <div class="chip-row">
            ${chipRow(level)}
          </div>
        </div>
      `;
    }

    function getSortNumber(level, key) {
      const toNum = value => {
        const n = Number(value);
        return Number.isFinite(n) ? n : 0;
      };

      switch (key) {
        case "views":
          return toNum(level.downloads);
        case "likes":
          return toNum(level.likes);
        case "comments":
          if (String(level.commentsCount || "") === "?" || level.commentsCount === null || level.commentsCount === undefined || level.commentsCount === "") return null;
          return toNum(level.commentsCount);
        case "stars":
          return toNum(level.stars);
        case "coins":
          return toNum(level.coins);
        case "length":
          return toNum(level.length);
        case "demon":
          return toNum(level.demon);
        case "featured":
          return toNum(level.featured);
        case "epic":
          return toNum(level.epic);
        case "downloads":
          return toNum(level.downloads);
        default:
          return toNum(level.originalIndex);
      }
    }

    function applyFeatureFilter(levels) {
      if (!featureOnly) return levels;
      return levels.filter(level => Number(level.stars || 0) > 0);
    }

    function getSortedLevels() {
      const levels = applyFeatureFilter([...currentLevels]);

      if (currentSort === "all") {
        levels.sort((a, b) => Number(a.originalIndex || 0) - Number(b.originalIndex || 0));
        if (currentSortDir === "asc") return levels;
        return levels.reverse();
      }

      return levels.sort((a, b) => {
        const va = getSortNumber(a, currentSort);
        const vb = getSortNumber(b, currentSort);

        const aMissing = va === null || Number.isNaN(va);
        const bMissing = vb === null || Number.isNaN(vb);

        if (aMissing && bMissing) {
          return Number(a.originalIndex || 0) - Number(b.originalIndex || 0);
        }
        if (aMissing) return 1;
        if (bMissing) return -1;

        if (va === vb) {
          return Number(a.originalIndex || 0) - Number(b.originalIndex || 0);
        }

        return currentSortDir === "asc" ? va - vb : vb - va;
      });
    }

    function renderLevels() {
      const levels = getSortedLevels();
      levelsCountText.textContent = `${levels.length} level${levels.length === 1 ? "" : "s"}`;

      if (!levels.length) {
        levelsGrid.innerHTML = '<div class="empty">No levels found.</div>';
        attachCopyHandlers();
        return;
      }

      levelsGrid.innerHTML = levels.map(level => levelCard(level)).join("");
      attachCopyHandlers();
      attachCardHandlers();
      preloadCommentCountsForTopLevels();
    }

    function attachCopyHandlers() {
      document.querySelectorAll("[data-copy-value]").forEach(el => {
        el.onclick = async (e) => {
          e.stopPropagation();
          await copyText(el.getAttribute("data-copy-value"));
        };
      });
    }

    function attachCardHandlers() {
      document.querySelectorAll(".card[data-level-id]").forEach(el => {
        el.onclick = () => {
          openLevelModalById(el.getAttribute("data-level-id"));
        };
      });
    }

    async function preloadCommentCountsForTopLevels() {
      const topLevels = getSortedLevels().slice(0, 8);

      for (const level of topLevels) {
        const levelID = String(level.levelID || "").trim();
        if (!levelID) continue;
        if (String(level.commentsCount || "") !== "?" || level.commentsLoaded) continue;
        if (loadingCommentCountIds.has(levelID)) continue;

        loadingCommentCountIds.add(levelID);

        fetch(`/api/level-comment-count?levelID=${encodeURIComponent(levelID)}`)
          .then(res => res.json().then(data => ({ res, data })))
          .then(({ res, data }) => {
            if (!res.ok) throw new Error(data.error || "Failed to load comment count.");
            updateLevelCommentCount(levelID, data.total);
          })
          .catch(() => {})
          .finally(() => {
            loadingCommentCountIds.delete(levelID);
          });
      }
    }

    function levelInfoItems(level) {
      return [
        ["Level ID", level.levelID],
        ["Level Name", level.levelName],
        ["User ID", level.userID],
        ["Level Version", level.levelVersion],
        ["Downloads", level.downloads],
        ["Likes", level.likes],
        ["Comments", level.commentsCount],
        ["Difficulty", level.difficulty],
        ["Length", level.length],
        ["Stars", level.stars],
        ["Featured", level.featured],
        ["Epic", level.epic],
        ["Demon", level.demon],
        ["Auto", level.auto],
        ["Two Player", level.twoPlayer],
        ["Original", level.original],
        ["Song ID", level.songID],
        ["Audio Track", level.audioTrack],
        ["Game Version", level.gameVersion],
        ["Coins", level.coins],
        ["Verified Coins", level.verifiedCoins],
        ["Demon Difficulty", level.demonDifficulty],
        ["Objects", level.objects],
        ["Set Completes", level.setCompletes],
        ["Stars Requested", level.starsRequested],
        ["Editor Time", level.editorTime],
        ["Editor Time Copies", level.editorTimeCopies],
        ["Copied ID", level.copiedID],
        ["Is Gauntlet", level.isGauntlet]
      ];
    }

    function renderModalLevel(level) {
      const items = levelInfoItems(level);
      modalGrid.innerHTML = items.map(([label, value]) => `
        <div class="modal-item">
          <span class="k">${escapeHtml(label)}</span>
          <span class="v copyable" data-copy-value="${escapeHtml(value ?? "")}">${escapeHtml(normalizeValue(value))}</span>
        </div>
      `).join("");

      const chips = [];
      if (String(level.featured) === "1") chips.push(`<span class="chip good">Featured</span>`);
      if (String(level.epic) === "1") chips.push(`<span class="chip warn">Epic</span>`);
      if (String(level.demon) === "1") chips.push(`<span class="chip bad">Demon</span>`);
      if (String(level.auto) === "1") chips.push(`<span class="chip">Auto</span>`);
      if (String(level.original) === "1") chips.push(`<span class="chip">Original</span>`);
      if (String(level.twoPlayer) === "1") chips.push(`<span class="chip">Two Player</span>`);
      if (String(level.isGauntlet) === "1") chips.push(`<span class="chip">Gauntlet</span>`);
      modalChips.innerHTML = chips.join("");

      attachCopyHandlers();
    }

    function updateCommentControls() {
      prevCommentsBtn.disabled = currentCommentsPage <= 0;
      nextCommentsBtn.disabled = !currentCommentsHasMore;
      modalCommentsPage.textContent = `Page ${currentCommentsPage + 1}`;
    }

    function updateLevelCommentCount(levelID, total) {
      const idx = currentLevels.findIndex(level => String(level.levelID) === String(levelID));
      if (idx === -1) return;
      const nextValue = String(total ?? 0);
      if (String(currentLevels[idx].commentsCount || "") === nextValue) return;
      currentLevels[idx].commentsCount = nextValue;
      currentLevels[idx].commentsLoaded = true;
      renderLevels();
    }

    async function loadLevelComments(levelID, page = 0) {
      currentCommentsPage = Math.max(0, page);
      modalCommentsState.textContent = "Loading comments...";
      modalCommentsSummary.textContent = "Loading comment page...";
      modalComments.innerHTML = "";
      updateCommentControls();

      try {
        const res = await fetch(`/api/level-comments?levelID=${encodeURIComponent(levelID)}&page=${currentCommentsPage}`);
        const data = await res.json();

        if (!res.ok) {
          throw new Error(data.error || "Failed to load comments.");
        }

        const comments = data.comments || [];
        currentCommentsTotal = Number(data.total || 0);
        currentCommentsHasMore = Boolean(data.hasMore);
        currentCommentsPage = Number(data.page || currentCommentsPage);

        updateCommentControls();
        updateLevelCommentCount(levelID, currentCommentsTotal);

        const amount = Number(data.amount || comments.length || 10);
        const offset = Number(data.offset || (currentCommentsPage * amount));
        const start = currentCommentsTotal ? offset + 1 : 0;
        const end = currentCommentsTotal ? Math.min(offset + comments.length, currentCommentsTotal) : comments.length;

        if (!comments.length) {
          modalCommentsState.textContent = "No comments found on this page.";
          modalCommentsSummary.textContent = currentCommentsTotal ? `Total comments: ${currentCommentsTotal}.` : "No comments found.";
          return;
        }

        modalCommentsState.textContent = `${comments.length} comment${comments.length === 1 ? "" : "s"} loaded.`;
        modalCommentsSummary.textContent = currentCommentsTotal
          ? `Showing ${start}-${end} of ${currentCommentsTotal} comments.`
          : `Showing ${comments.length} comments.`;

        modalComments.innerHTML = comments.map(comment => `
          <div class="comment-card">
            <div class="comment-top">
              <div class="comment-author">${escapeHtml(comment.author || "Unknown")}</div>
              <div class="comment-meta">
                <span>Likes: ${escapeHtml(normalizeValue(comment.likes))}</span>
                <span>Percent: ${escapeHtml(normalizeValue(comment.percent))}</span>
                <span>${escapeHtml(normalizeValue(comment.age))}</span>
              </div>
            </div>
            <div class="comment-body">${escapeHtml(normalizeValue(comment.comment))}</div>
          </div>
        `).join("");
      } catch (err) {
        modalCommentsState.textContent = err.message;
        modalCommentsSummary.textContent = "Could not load comments.";
        modalComments.innerHTML = "";
        currentCommentsHasMore = false;
        updateCommentControls();
      }
    }

    async function openLevelModalById(levelID) {
      const level = currentLevels.find(item => String(item.levelID) === String(levelID));
      if (!level) return;

      currentModalLevelID = String(level.levelID || "");
      modalTitle.textContent = level.levelName || "Untitled Level";
      modalSub.textContent = "Level ID: " + normalizeValue(level.levelID);
      renderModalLevel(level);
      levelModal.classList.add("open");
      await loadLevelComments(level.levelID, 0);
    }

    async function changeCommentsPage(direction) {
      if (!currentModalLevelID) return;
      const level = currentLevels.find(item => String(item.levelID) === String(currentModalLevelID));
      if (!level) return;

      const nextPage = currentCommentsPage + direction;
      if (nextPage < 0) return;
      if (direction > 0 && !currentCommentsHasMore) return;

      await loadLevelComments(level.levelID, nextPage);
    }

    function closeModal() {
      levelModal.classList.remove("open");
      currentModalLevelID = "";
      currentCommentsPage = 0;
      currentCommentsTotal = 0;
      currentCommentsHasMore = false;
      modalCommentsState.textContent = "Open a level to load the first page of comments.";
      modalCommentsSummary.textContent = "";
      modalCommentsPage.textContent = "Page 1";
      modalComments.innerHTML = "";
      updateCommentControls();
    }

    levelModal.addEventListener("click", (e) => {
      if (e.target === levelModal) closeModal();
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") closeModal();
    });

    window.openLevelModalById = openLevelModalById;
    window.closeModal = closeModal;
    window.changeCommentsPage = changeCommentsPage;

    function updateSortDirIcon() {
      sortDirIcon.className = currentSortDir === "asc"
        ? "fa-solid fa-arrow-up-wide-short"
        : "fa-solid fa-arrow-down-wide-short";
    }

    function updateFeatureButton() {
      featureBtn.classList.toggle("active", featureOnly);
    }

    function changeSort() {
      currentSort = sortSelect.value;
      renderLevels();
    }

    function toggleSortDir() {
      currentSortDir = currentSortDir === "asc" ? "desc" : "asc";
      updateSortDirIcon();
      renderLevels();
    }

    function toggleFeatureFilter() {
      featureOnly = !featureOnly;
      updateFeatureButton();
      renderLevels();
    }

    window.changeSort = changeSort;
    window.toggleSortDir = toggleSortDir;
    window.toggleFeatureFilter = toggleFeatureFilter;

    async function loadData() {
      const username = usernameInput.value.trim();
      if (!username) {
        statusText.textContent = "Please enter a username.";
        return;
      }

      setLoading(true);
      statusText.textContent = "Fetching user info...";

      try {
        const userRes = await fetch(`/api/user?username=${encodeURIComponent(username)}`);
        const userData = await userRes.json();

        if (!userRes.ok || !userData.user) {
          throw new Error(userData.error || "User not found.");
        }

        currentUserId = String(userData.user.userID || "").trim();
        renderUser(userData.user);
        statusText.textContent = "Loading levels...";

        const levelsRes = await fetch(`/api/levels?userID=${encodeURIComponent(currentUserId)}`);
        const levelsData = await levelsRes.json();

        if (!levelsRes.ok) {
          throw new Error(levelsData.error || "Could not load levels.");
        }

        currentLevels = (levelsData.levels || []).map((level, index) => ({
          ...level,
          originalIndex: Number(level.originalIndex ?? index)
        }));

        renderLevels();
        statusText.textContent = `Loaded ${currentLevels.length} levels.`;
        displayStatus.textContent = "Loaded";
      } catch (err) {
        currentUser = null;
        currentLevels = [];
        currentUserId = "";
        displayUsername.textContent = "—";
        displaySub.textContent = "Error loading data.";
        displayUserID.textContent = "—";
        displayAccountID.textContent = "—";
        displayRank.textContent = "—";
        displayStatus.textContent = "Error";
        levelsCountText.textContent = "0 levels";
        achievementGrid.innerHTML = "";
        levelsGrid.innerHTML = '<div class="empty">Failed to load data.</div>';
        statusText.textContent = err.message;
      } finally {
        setLoading(false);
        attachCopyHandlers();
        attachCardHandlers();
      }
    }

    usernameInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") loadData();
    });

    updateSortDirIcon();
    updateFeatureButton();
    loadData();
  </script>
</body>
</html>
"""


@app.route("/")
def index():
    return render_template_string(HTML)


@app.route("/api/user")
def api_user():
    username = request.args.get("username", "").strip()
    if not username:
        return jsonify({"error": "Username is required."}), 400

    try:
        user = get_user_by_username(username.lower())
        if not user:
            return jsonify({"error": "User not found."}), 404
        return jsonify({"user": user})
    except requests.HTTPError as e:
        return jsonify({"error": str(e)}), 429
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/levels")
def api_levels():
    user_id = request.args.get("userID", "").strip()
    if not user_id:
        return jsonify({"error": "userID is required."}), 400

    try:
        levels = get_all_levels_by_user_id(user_id)
        return jsonify(
            {
                "levels": levels,
                "count": len(levels),
            }
        )
    except requests.HTTPError as e:
        return jsonify({"error": str(e)}), 429
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/level-comment-count")
def api_level_comment_count():
    level_id = request.args.get("levelID", "").strip()
    if not level_id:
        return jsonify({"error": "levelID is required."}), 400

    try:
        total = get_level_comment_count(level_id)
        return jsonify({"levelID": level_id, "total": total})
    except requests.HTTPError as e:
        return jsonify({"error": str(e)}), 429
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/level-comments")
def api_level_comments():
    level_id = request.args.get("levelID", "").strip()
    if not level_id:
        return jsonify({"error": "levelID is required."}), 400

    page_raw = request.args.get("page", "0").strip()
    try:
        page = max(0, int(page_raw))
    except ValueError:
        return jsonify({"error": "page must be a number."}), 400

    try:
        comments, page_info = fetch_level_comments_page(level_id, page)
        total = int(page_info.get("total", len(comments)) or 0)
        offset = int(page_info.get("offset", page * COMMENTS_PAGE_SIZE) or 0)
        amount = int(page_info.get("amount", COMMENTS_PAGE_SIZE) or COMMENTS_PAGE_SIZE)
        has_more = (offset + len(comments)) < total

        return jsonify(
            {
                "comments": comments,
                "count": len(comments),
                "total": total,
                "page": page,
                "offset": offset,
                "amount": amount,
                "hasMore": has_more,
            }
        )
    except requests.HTTPError as e:
        return jsonify({"error": str(e)}), 429
    except Exception as e:
        return jsonify({"error": str(e)}), 500


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)