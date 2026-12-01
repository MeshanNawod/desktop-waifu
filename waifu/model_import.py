"""Add your own 3D characters: import a .vrm / .fbx file, or download a .vrm from a direct link.

Imported models go to %APPDATA%\\DesktopWaifu\\models (never into the program folder), so they survive updates
and stay private to this PC. Before importing, the model's own license (VRM meta) is read and shown, so the user
can check they are allowed to use it.
"""
from __future__ import annotations

import json
import re
import shutil
import struct
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable

from .config import APP_DIR

USER_MODELS = APP_DIR / "models"
MAX_DOWNLOAD = 400 * 1024 * 1024          # 400 MB is far beyond any normal VRM
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".tga", ".bmp", ".webp"}


class ImportError_(Exception):
    """A model that can't be imported, with a message meant for the user."""


# ---------------------------------------------------------------- license / meta
def _glb_json(path: Path) -> dict:
    with open(path, "rb") as f:
        head = f.read(20)
        if len(head) < 20 or head[:4] != b"glTF":
            raise ImportError_("This isn't a VRM / glTF binary file.")
        n, kind = struct.unpack("<II", head[12:20])
        if kind != 0x4E4F534A:   # "JSON"
            raise ImportError_("This file is damaged (no JSON chunk).")
        return json.loads(f.read(n).decode("utf-8", "replace"))


def vrm_meta(path: str | Path) -> dict:
    """Name, authors and usage permissions from a .vrm (VRM 1.0 or 0.x). Raises ImportError_ if not a VRM."""
    j = _glb_json(Path(path))
    ext = j.get("extensions", {})
    if "VRMC_vrm" in ext:
        m = ext["VRMC_vrm"].get("meta", {})
        who = {"onlyAuthor": "only the author", "onlySeparatelyLicensedPerson": "only people the author licensed",
               "everyone": "everyone"}.get(m.get("avatarPermission", ""), m.get("avatarPermission", "not stated"))
        return {
            "version": "1.0", "name": m.get("name", ""), "authors": ", ".join(m.get("authors", [])),
            "license": m.get("licenseUrl", ""), "who": who, "everyone": m.get("avatarPermission") == "everyone",
            "commercial": m.get("commercialUsage", ""), "redistribute": bool(m.get("allowRedistribution", False)),
            "other": m.get("otherLicenseUrl", ""),
        }
    if "VRM" in ext:
        m = ext["VRM"].get("meta", {})
        allowed = m.get("allowedUserName", "")
        who = {"OnlyAuthor": "only the author", "ExplicitlyLicensedPerson": "only people the author licensed",
               "Everyone": "everyone"}.get(allowed, allowed or "not stated")
        return {
            "version": "0.x", "name": m.get("title", ""), "authors": m.get("author", ""),
            "license": m.get("licenseName", ""), "who": who, "everyone": allowed == "Everyone",
            "commercial": m.get("commercialUssageName", ""), "redistribute": m.get("licenseName", "") in
            ("CC0", "CC_BY", "CC_BY_SA"), "other": m.get("otherLicenseUrl", "") or m.get("otherPermissionUrl", ""),
        }
    raise ImportError_("This is a glTF file but not a VRM avatar (it has no humanoid VRM data).")


def describe(meta: dict) -> str:
    """Short, plain-English license summary for the confirm step."""
    lines = [f"<b>{meta.get('name') or 'Unnamed model'}</b>"]
    if meta.get("authors"):
        lines.append(f"By: {meta['authors']}")
    lines.append(f"Who may use this avatar: <b>{meta.get('who', 'not stated')}</b>")
    if meta.get("license"):
        lines.append(f"License: {meta['license']}")
    if meta.get("other"):
        lines.append(f"More terms: {meta['other']}")
    if not meta.get("everyone"):
        lines.append("<span style='color:#c2185b'>The author limits who may use this model. Only import it if you are "
                     "that person or have their permission.</span>")
    return "<br>".join(lines)


# ---------------------------------------------------------------- importing
def _safe_name(name: str) -> str:
    name = re.sub(r"[^\w\- .()]+", "_", name, flags=re.UNICODE).strip(" ._")
    return (name or "model")[:60]


def _unique(path: Path) -> Path:
    if not path.exists():
        return path
    for i in range(2, 999):
        p = path.with_name(f"{path.stem} ({i}){path.suffix}")
        if not p.exists():
            return p
    raise ImportError_("Too many models with the same name.")


def import_file(src: str | Path, name: str = "") -> Path:
    """Copy a .vrm (or an .fbx with its textures) into the user's model folder. Returns the path to pick."""
    src = Path(src)
    if not src.is_file():
        raise ImportError_("File not found.")
    USER_MODELS.mkdir(parents=True, exist_ok=True)
    ext = src.suffix.lower()
    if ext == ".vrm":
        meta = vrm_meta(src)    # validates the file
        dst = _unique(USER_MODELS / f"{_safe_name(name or meta.get('name') or src.stem)}.vrm")
        shutil.copy2(src, dst)
        return dst
    if ext == ".fbx":
        folder = _unique(USER_MODELS / _safe_name(name or src.stem))
        folder.mkdir(parents=True)
        dst = folder / f"{_safe_name(src.stem)}.fbx"
        shutil.copy2(src, dst)
        # bring its textures along: Name.fbm/, textures/ and images next to the file
        for d in (src.parent / f"{src.stem}.fbm", src.parent / "textures"):
            if d.is_dir():
                out = folder / ("textures" if d.name == "textures" else f"{dst.stem}.fbm")
                out.mkdir(exist_ok=True)
                for f in d.iterdir():
                    if f.suffix.lower() in IMAGE_EXT and f.is_file():
                        shutil.copy2(f, out / f.name)
        for f in src.parent.iterdir():
            if f.suffix.lower() in IMAGE_EXT and f.is_file():
                shutil.copy2(f, folder / f.name)
        cj = src.with_name("character.json")
        (folder / "character.json").write_text(cj.read_text(encoding="utf-8") if cj.exists() else
                                               json.dumps({"name": name or src.stem}, indent=2), encoding="utf-8")
        return dst
    raise ImportError_("Pick a .vrm file (recommended: it can move, pose and show feelings) or an .fbx file.")


def download(url: str, progress: Callable[[int, int], None] | None = None) -> Path:
    """Download a .vrm from a direct https link into a temp file and check it is a VRM. Returns the temp path."""
    url = url.strip()
    u = urllib.parse.urlparse(url)
    if u.scheme != "https" or not u.netloc:
        raise ImportError_("Use a direct https:// link to a .vrm file.")
    req = urllib.request.Request(url, headers={"User-Agent": "DesktopWaifu model importer"})
    tmp = Path(tempfile.mkstemp(suffix=".vrm", prefix="waifu_dl_")[1])
    try:
        with urllib.request.urlopen(req, timeout=30) as r, open(tmp, "wb") as f:
            ctype = r.headers.get("Content-Type", "")
            if "text/html" in ctype:
                raise ImportError_("That link opens a web page, not a file. Copy the direct download link of the "
                                   ".vrm (or download it in your browser and use \"Choose a file\").")
            total = int(r.headers.get("Content-Length") or 0)
            if total > MAX_DOWNLOAD:
                raise ImportError_("That file is too big to be a character model.")
            got = 0
            while True:
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                got += len(chunk)
                if got > MAX_DOWNLOAD:
                    raise ImportError_("That file is too big to be a character model.")
                f.write(chunk)
                if progress:
                    progress(got, total)
        vrm_meta(tmp)           # must be a real VRM
        return tmp
    except ImportError_:
        tmp.unlink(missing_ok=True)
        raise
    except Exception as e:  # noqa: BLE001
        tmp.unlink(missing_ok=True)
        raise ImportError_(f"Download failed: {e}") from e


def user_models() -> tuple[list[Path], list[Path]]:
    """(vrm files, fbx files) the user imported."""
    if not USER_MODELS.is_dir():
        return [], []
    vrms = sorted(USER_MODELS.glob("*.vrm"))
    fbxs = sorted(USER_MODELS.glob("*/*.fbx"))
    return vrms, fbxs


def remove(path: str | Path) -> None:
    """Delete an imported model (only ever inside the user's model folder)."""
    p = Path(path).resolve()
    root = USER_MODELS.resolve()
    if root not in p.parents:
        raise ImportError_("Only models you added yourself can be removed.")
    if p.suffix.lower() == ".fbx" and p.parent != root:
        shutil.rmtree(p.parent)
    else:
        p.unlink(missing_ok=True)
