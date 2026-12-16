"""从公开 GitHub Release 校验并加载本项目的两个镜像。宿主机仅需 Python 标准库。"""

import hashlib
import json
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ASSET = "foxhole-hub-linux-amd64.tar.gz"


def check(ok, message):
    if not ok:
        raise SystemExit(message)


def download(url, target=None):
    cmd = [
        "curl",
        "--proto",
        "=https",
        "--proto-redir",
        "=https",
        "-fsSL",
        "--connect-timeout",
        "12",
        "--max-time",
        "600" if target else "30",
        "--retry",
        "2",
        "--user-agent",
        "foxhole-hub-updater",
        url,
    ]
    if target:
        subprocess.run([*cmd, "-o", target], check=True)
        return None
    return json.loads(subprocess.check_output(cmd))


def load_images(archive, sha):
    expected = {f"foxhole-hub-{service}:{sha}" for service in ("api", "web")}
    with tarfile.open(archive, "r:gz") as tar:
        manifest = json.load(tar.extractfile("manifest.json"))
        names = {
            tag.removeprefix("docker.io/library/")
            for entry in manifest
            for tag in entry.get("RepoTags") or []
        }
    check(names == expected, "镜像名称或版本不匹配")
    subprocess.run(["docker", "load", "-i", archive], stdout=sys.stderr, check=True)
    images = json.loads(subprocess.check_output(["docker", "image", "inspect", *sorted(expected)]))
    for image in images:
        revision = image["Config"]["Labels"].get("org.opencontainers.image.revision")
        check(revision == sha and image["Architecture"] == "amd64", "镜像提交或架构不匹配")


def fetch(repository, current, root):
    check(platform.machine() in ("amd64", "x86_64"), "目前预构建包支持 Linux amd64")
    check(re.fullmatch(r"[\w.-]+/[\w.-]+", repository), "仓库名无效")
    api = f"https://api.github.com/repos/{repository}"
    release = download(f"{api}/releases/latest")
    tag = release["tag_name"]
    check(not release["draft"] and not release["prerelease"], "跳过非正式版本")
    check(release["author"]["login"] == "github-actions[bot]", "只接受自动构建发布的版本")
    check(re.fullmatch(r"build-[0-9a-f]{40}", tag), "版本号无效")
    sha = tag.removeprefix("build-")
    if current == sha:
        return sha
    ref = download(f"{api}/git/ref/tags/{tag}")
    check(ref["object"]["sha"] == sha, "版本标签与提交不匹配")
    [asset] = [a for a in release["assets"] if a["name"] == ASSET and a["state"] == "uploaded"]
    digest = asset.get("digest") or ""
    check(re.fullmatch(r"sha256:[0-9a-f]{64}", digest), "缺少 GitHub 提供的完整性校验值")
    check(shutil.disk_usage(root).free > asset["size"] * 4 + 512 * 1024**2, "磁盘空间不足")
    with tempfile.TemporaryDirectory(dir=root) as folder:
        archive = Path(folder) / ASSET
        download(f"https://github.com/{repository}/releases/download/{tag}/{ASSET}", archive)
        with archive.open("rb") as f:
            actual = hashlib.file_digest(f, "sha256").hexdigest()
        check(f"sha256:{actual}" == digest, "构建包校验失败")
        load_images(archive, sha)
    return sha


if __name__ == "__main__":
    print(fetch(*sys.argv[1:]))
