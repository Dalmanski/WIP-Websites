#!/usr/bin/env python3
import requests


BASE_URL = "https://www.boomlings.com/database"
COMMON_SECRET = "Wmfd2893gb7"
GAME_VERSION = 21
BINARY_VERSION = 35
GDW = 0


def split_robtop_pairs(blob: str) -> dict:
    parts = blob.split(":")
    data = {}
    for i in range(0, len(parts) - 1, 2):
        data[parts[i]] = parts[i + 1]
    return data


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
    headers = {
        "User-Agent": "",
        "Content-Type": "application/x-www-form-urlencoded",
    }

    r = requests.post(url, data=payload, headers=headers, timeout=30)
    r.raise_for_status()

    text = r.text.strip()
    if not text or text == "-1":
        return None

    first_part = text.split("#", 1)[0]
    user = split_robtop_pairs(first_part)

    return {
        "username": user.get("1", ""),
        "userID": user.get("2", ""),
        "accountID": user.get("16", ""),
    }


def get_all_levels_by_user_id(user_id: str):
    url = f"{BASE_URL}/getGJLevels21.php"
    headers = {
        "User-Agent": "",
        "Content-Type": "application/x-www-form-urlencoded",
    }

    all_levels = []
    page = 0

    while True:
        payload = {
            "secret": COMMON_SECRET,
            "gameVersion": GAME_VERSION,
            "binaryVersion": BINARY_VERSION,
            "gdw": GDW,
            "type": 5,
            "str": str(user_id),
            "page": page,
            "total": 0,
        }

        r = requests.post(url, data=payload, headers=headers, timeout=30)
        r.raise_for_status()

        text = r.text.strip()
        if not text or text == "-1":
            break

        first_part = text.split("#", 1)[0].strip()
        if not first_part:
            break

        level_blobs = [x for x in first_part.split("|") if x]
        if not level_blobs:
            break

        for blob in level_blobs:
            level = split_robtop_pairs(blob)
            all_levels.append(
                {
                    "levelID": level.get("1", ""),
                    "levelName": level.get("2", ""),
                    "levelVersion": level.get("5", ""),
                    "userID": level.get("6", ""),
                    "difficulty": level.get("9", ""),
                    "downloads": level.get("10", ""),
                    "audioTrack": level.get("12", ""),
                    "gameVersion": level.get("13", ""),
                    "likes": level.get("14", ""),
                    "length": level.get("15", ""),
                    "stars": level.get("18", ""),
                    "featured": level.get("19", ""),
                    "epic": level.get("42", ""),
                    "demon": level.get("17", ""),
                    "auto": level.get("25", ""),
                    "description": level.get("3", ""),
                    "songID": level.get("35", ""),
                    "coins": level.get("37", ""),
                    "original": level.get("30", ""),
                }
            )

        if len(level_blobs) < 10:
            break

        page += 1

    return all_levels


if __name__ == "__main__":
    username = "XXDalmanskiXX"

    user = get_user_by_username(username)
    if not user:
        print("User not found.")
        raise SystemExit(1)

    print(f"Username: {user['username']}")
    print(f"User ID: {user['userID']}")
    print(f"Account ID: {user['accountID']}")
    print()

    levels = get_all_levels_by_user_id(user["userID"])
    print(f"Found {len(levels)} levels:\n")

    for lvl in levels:
        print(f"{lvl['levelID']} | {lvl['levelName']} | stars={lvl['stars']} | likes={lvl['likes']}")