#!/usr/bin/env python3
"""題庫加密工具（每人一組密碼）。

題庫原文放在 src/（不上傳到 GitHub，已列入 .gitignore）。
網站上只放加密後的 data.enc：題庫用一把隨機的「資料金鑰」加密，
這把金鑰再分別用每個人的密碼各包一份。任何一組有效密碼都能解開，
登入後畫面會出現那組密碼名稱的浮水印。

密碼清單在 src/keys.json（不上傳）；另外用「管理者」密碼加密一份成 keys.enc，
換電腦時可以用管理者密碼還原。

用法：
  python3 tools/vault.py list                  # 列出所有密碼
  python3 tools/vault.py add 名稱 [--admin]    # 新增一組隨機密碼
  python3 tools/vault.py remove 名稱           # 停用某一組密碼
  python3 tools/vault.py rename 舊名稱 新名稱   # 改浮水印名稱（密碼不變）
  python3 tools/vault.py encrypt               # src/ → data.enc、keys.enc（改完要執行）
  QUIZ_PW=管理者密碼 python3 tools/vault.py decrypt   # data.enc、keys.enc → src/
"""
import base64, getpass, hashlib, json, os, secrets, struct, sys
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
OUT = os.path.join(ROOT, "data.enc")
KEYS_ENC = os.path.join(ROOT, "keys.enc")
KEYS_JSON = os.path.join(SRC, "keys.json")
ITER = 300000
ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"  # 去掉容易看錯的 i l o 0 1

# 題庫載入順序（＝首頁科目順序）。新增科目時把檔名加在這裡。
SCRIPTS = [
    "data/history-115-1-2.js",
    "data/history-115-1-3.js",
    "data/chinese-115-1-3.js",
    "data/chinese-115-1-2.js",
    "data/english-abc-2026-09.js",
    "data/math-115-1-2.js",
    "data/biology-115-1-2.js",
    "data/geography-115-1-2.js",
]

b64 = lambda b: base64.b64encode(b).decode()
unb64 = base64.b64decode


def kdf(pw, salt, it):
    return hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, it, 32)


def load_keys():
    if not os.path.exists(KEYS_JSON):
        return []
    with open(KEYS_JSON, encoding="utf-8") as f:
        return json.load(f)


def save_keys(keys):
    os.makedirs(SRC, exist_ok=True)
    with open(KEYS_JSON, "w", encoding="utf-8") as f:
        json.dump(keys, f, ensure_ascii=False, indent=1)


def new_password():
    return "".join(secrets.choice(ALPHABET) for _ in range(8))


def bundle():
    scripts = []
    for name in SCRIPTS:
        with open(os.path.join(SRC, name), encoding="utf-8") as f:
            scripts.append({"name": name, "code": f.read()})
    images = {}
    imgdir = os.path.join(SRC, "img")
    for fn in sorted(os.listdir(imgdir)) if os.path.isdir(imgdir) else []:
        mime = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg"}.get(fn.rsplit(".", 1)[-1].lower())
        if mime:
            with open(os.path.join(imgdir, fn), "rb") as f:
                images["img/" + fn] = "data:%s;base64,%s" % (mime, b64(f.read()))
    return json.dumps({"v": 2, "scripts": scripts, "images": images}, ensure_ascii=False).encode("utf-8"), len(scripts), len(images)


def encrypt():
    keys = load_keys()
    if not keys:
        sys.exit("src/keys.json 沒有任何密碼，先用 add 新增")
    admins = [k for k in keys if k.get("admin")]
    if not admins:
        sys.exit("至少要有一組管理者密碼（add 名稱 --admin）")
    plain, ns, ni = bundle()
    dk = AESGCM.generate_key(256)  # 每次重新產生資料金鑰，停用的密碼就徹底失效
    salt = os.urandom(16)
    entries = []
    for k in keys:
        iv = os.urandom(12)
        wrapped = json.dumps({"k": b64(dk), "name": k["name"]}, ensure_ascii=False).encode("utf-8")
        entries.append({"iv": b64(iv), "ct": b64(AESGCM(kdf(k["pw"], salt, ITER)).encrypt(iv, wrapped, None))})
    secrets.SystemRandom().shuffle(entries)
    header = json.dumps({"iter": ITER, "salt": b64(salt), "keys": entries}).encode("utf-8")
    iv = os.urandom(12)
    ct = AESGCM(dk).encrypt(iv, plain, None)
    with open(OUT, "wb") as f:
        f.write(b"QZ2" + struct.pack(">I", len(header)) + header + iv + ct)
    # 密碼清單備份：用第一組管理者密碼加密
    ksalt, kiv = os.urandom(16), os.urandom(12)
    kct = AESGCM(kdf(admins[0]["pw"], ksalt, ITER)).encrypt(kiv, json.dumps(keys, ensure_ascii=False).encode("utf-8"), None)
    with open(KEYS_ENC, "wb") as f:
        f.write(b"QK1" + struct.pack(">I", ITER) + ksalt + kiv + kct)
    print("已加密 %d 個題庫、%d 張圖、%d 組密碼 → data.enc（%d KB）" % (ns, ni, len(keys), os.path.getsize(OUT) // 1024))


def decrypt():
    pw = os.environ.get("QUIZ_PW") or getpass.getpass("密碼：")
    with open(OUT, "rb") as f:
        buf = f.read()
    assert buf[:3] == b"QZ2", "不是題庫檔"
    (hl,) = struct.unpack(">I", buf[3:7])
    header = json.loads(buf[7:7 + hl])
    iv, ct = buf[7 + hl:19 + hl], buf[19 + hl:]
    kek = AESGCM(kdf(pw, unb64(header["salt"]), header["iter"]))
    dk = None
    for e in header["keys"]:
        try:
            dk = unb64(json.loads(kek.decrypt(unb64(e["iv"]), unb64(e["ct"]), None))["k"])
            break
        except Exception:
            pass
    if dk is None:
        sys.exit("密碼錯誤")
    data = json.loads(AESGCM(dk).decrypt(iv, ct, None))
    for s in data["scripts"]:
        p = os.path.join(SRC, s["name"])
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(s["code"])
    for name, uri in data["images"].items():
        p = os.path.join(SRC, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(unb64(uri.split(",", 1)[1]))
    msg = "已解開到 src/：%d 個題庫、%d 張圖" % (len(data["scripts"]), len(data["images"]))
    if os.path.exists(KEYS_ENC):
        with open(KEYS_ENC, "rb") as f:
            kb = f.read()
        (it,) = struct.unpack(">I", kb[3:7])
        try:
            keys = json.loads(AESGCM(kdf(pw, kb[7:23], it)).decrypt(kb[23:35], kb[35:], None))
            save_keys(keys)
            msg += "、%d 組密碼" % len(keys)
        except Exception:
            msg += "（這不是管理者密碼，所以沒有還原密碼清單）"
    print(msg)


def cmd_list():
    for k in load_keys():
        print("%-8s %s%s" % (k["pw"], k["name"], "（管理者）" if k.get("admin") else ""))


def cmd_add(name, admin=False):
    keys = load_keys()
    if any(k["name"] == name for k in keys):
        sys.exit("已經有「%s」了" % name)
    used = {k["pw"] for k in keys}
    pw = new_password()
    while pw in used:
        pw = new_password()
    keys.append({"name": name, "pw": pw, **({"admin": True} if admin else {})})
    save_keys(keys)
    print("新增 %s：%s" % (name, pw))


def cmd_remove(name):
    keys = load_keys()
    left = [k for k in keys if k["name"] != name]
    if len(left) == len(keys):
        sys.exit("找不到「%s」" % name)
    save_keys(left)
    print("已停用 %s（記得執行 encrypt 並上傳）" % name)


def cmd_rename(old, new):
    keys = load_keys()
    for k in keys:
        if k["name"] == old:
            k["name"] = new
            save_keys(keys)
            print("已改名 %s → %s" % (old, new))
            return
    sys.exit("找不到「%s」" % old)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["encrypt"]:
        encrypt()
    elif a[:1] == ["decrypt"]:
        decrypt()
    elif a[:1] == ["list"]:
        cmd_list()
    elif a[:1] == ["add"] and len(a) >= 2:
        cmd_add(a[1], "--admin" in a)
    elif a[:1] == ["remove"] and len(a) == 2:
        cmd_remove(a[1])
    elif a[:1] == ["rename"] and len(a) == 3:
        cmd_rename(a[1], a[2])
    else:
        sys.exit(__doc__)
