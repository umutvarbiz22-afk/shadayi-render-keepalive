#!/usr/bin/env python3
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

CHANNEL_ID = "UCGTn1iqyKtbHDW2xlNB4sKw"
RELEASE_TAG = "istiqlal-arabi-mirror"
REPO = os.environ.get("GITHUB_REPOSITORY", "umutvarbiz22-afk/shadayi-render-keepalive")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"


def fetch_text(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ar,en;q=0.8"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="ignore")


def discover_all_channel_videos():
    by_id = {}
    # 1. Official Atom Feed
    try:
        xml = fetch_text(f"https://www.youtube.com/feeds/videos.xml?channel_id={CHANNEL_ID}")
        for entry in re.findall(r"<entry\b[^>]*>([\s\S]*?)</entry>", xml, re.I):
            vm = re.search(r"<yt:videoId>([^<]+)</yt:videoId>", entry, re.I)
            tm = re.search(r"<title>([^<]+)</title>", entry, re.I)
            dm = re.search(r"<media:description>([\s\S]*?)</media:description>", entry, re.I)
            if vm:
                vid = vm.group(1).strip()
                by_id[vid] = {
                    "id": vid,
                    "title": (tm.group(1).strip() if tm else ""),
                    "description": (dm.group(1).strip() if dm else ""),
                }
    except Exception as e:
        print("RSS warning:", e)

    # 2. Full /shorts and /videos tabs
    for tab in ("https://www.youtube.com/@istiqlal_arabi/shorts", "https://www.youtube.com/@istiqlal_arabi/videos"):
        try:
            html = fetch_text(tab, timeout=25)
            for vid in re.findall(r'"videoId":"([A-Za-z0-9_-]{11})"', html):
                if vid not in by_id:
                    by_id[vid] = {"id": vid, "title": "", "description": ""}
        except Exception as e:
            print("Tab warning:", tab, e)

    print(f"Discovered {len(by_id)} unique Istiqlal Arabi videos.")
    return list(by_id.values())


def discover_invidious_hosts():
    hosts = ["https://yt.chocolatemoo53.com"]
    try:
        inst = json.loads(fetch_text("https://api.invidious.io/instances.json?sort_by=health", timeout=12))
        for _, meta in inst:
            if isinstance(meta, dict) and meta.get("type") == "https" and meta.get("api") and meta.get("uri"):
                u = str(meta["uri"]).rstrip("/")
                if u not in hosts:
                    hosts.append(u)
    except Exception:
        pass
    return hosts[:5]


def download_single_video(vid, out_mp4):
    # Method 1: yt-dlp with local bgutil POT HTTP server on 127.0.0.1:4416
    yt_url = f"https://www.youtube.com/watch?v={vid}"
    base_no_ext = os.path.splitext(out_mp4)[0]
    for client_arg in (
        "youtube:player_client=web,mweb",
        "youtube:player_client=tv,ios,mweb",
    ):
        try:
            cmd = [
                "yt-dlp", "-4", "--no-playlist", "--no-warnings",
                "--js-runtimes", "node",
                "--extractor-args", client_arg,
                "--extractor-args", "youtubepot-bgutilhttp:base_url=http://127.0.0.1:4416",
                "-f", "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/best[height<=720][ext=mp4]/best[height<=720]/best",
                "--merge-output-format", "mp4",
                "--max-filesize", "90M",
                "--print-json",
                "-o", base_no_ext + ".%(ext)s",
                yt_url,
            ]
            raw = subprocess.check_output(cmd, stderr=subprocess.STDOUT, text=True, timeout=180)
            produced = base_no_ext + ".mp4"
            if os.path.exists(produced) and os.path.getsize(produced) > 4096:
                if os.path.abspath(produced) != os.path.abspath(out_mp4):
                    shutil.move(produced, out_mp4)
                jlines = [ln for ln in raw.splitlines() if ln.strip().startswith("{")]
                meta = json.loads(jlines[-1]) if jlines else {}
                return {
                    "duration": float(meta.get("duration") or 0.0),
                    "title": str(meta.get("title") or "").strip(),
                    "description": str(meta.get("description") or "").strip(),
                }
        except Exception as e:
            print(f"  yt-dlp ({client_arg}) note for {vid}: {str(e)[-220:]}")

    # Method 2: Public Invidious API (?local=true) adaptive H.264 MP4 + M4A mux
    for host in discover_invidious_hosts():
        vp = out_mp4 + ".v.mp4"
        ap = out_mp4 + ".a.m4a"
        try:
            info = json.loads(fetch_text(f"{host}/api/v1/videos/{vid}?local=true", timeout=18))
            dur = float(info.get("lengthSeconds") or 0.0)
            title = str(info.get("title") or "").strip()
            desc = str(info.get("description") or "").strip()

            fstreams = info.get("formatStreams") or []
            mp4s = [s for s in fstreams if "mp4" in str(s.get("type", "")).lower() and s.get("url")]
            if mp4s:
                su = mp4s[-1]["url"]
                if su.startswith("/"):
                    su = host + su
                with urllib.request.urlopen(urllib.request.Request(su, headers={"User-Agent": UA}), timeout=90) as r, open(out_mp4, "wb") as f:
                    shutil.copyfileobj(r, f)
                if os.path.exists(out_mp4) and os.path.getsize(out_mp4) > 4096:
                    return {"duration": dur, "title": title, "description": desc}

            afs = info.get("adaptiveFormats") or []
            v_cand = None
            for it in ("136", "135", "134", "133", "160", "398", "787"):
                v_cand = next((x for x in afs if str(x.get("itag")) == it and x.get("url")), None)
                if v_cand:
                    break
            a_cand = None
            for it in ("140", "139", "251", "250", "249"):
                a_cand = next((x for x in afs if str(x.get("itag")) == it and x.get("url")), None)
                if a_cand:
                    break
            if v_cand:
                vu = v_cand["url"] if not str(v_cand["url"]).startswith("/") else (host + v_cand["url"])
                with urllib.request.urlopen(urllib.request.Request(vu, headers={"User-Agent": UA}), timeout=90) as rv, open(vp, "wb") as fv:
                    shutil.copyfileobj(rv, fv)
                if a_cand:
                    au = a_cand["url"] if not str(a_cand["url"]).startswith("/") else (host + a_cand["url"])
                    with urllib.request.urlopen(urllib.request.Request(au, headers={"User-Agent": UA}), timeout=90) as ra, open(ap, "wb") as fa:
                        shutil.copyfileobj(ra, fa)
                    subprocess.check_call(["ffmpeg", "-y", "-v", "error", "-i", vp, "-i", ap, "-c:v", "copy", "-c:a", "aac", "-movflags", "+faststart", out_mp4])
                else:
                    shutil.move(vp, out_mp4)
                if os.path.exists(out_mp4) and os.path.getsize(out_mp4) > 4096:
                    return {"duration": dur, "title": title, "description": desc}
        except Exception as e:
            print(f"  invidious ({host}) note for {vid}: {e}")
        finally:
            for p in (vp, ap):
                if os.path.exists(p):
                    os.remove(p)
    return None


def main():
    max_new = int(os.environ.get("MAX_NEW_VIDEOS", "30"))
    force_vid = os.environ.get("FORCE_VIDEO_ID", "").strip()

    # Ensure release exists
    chk = subprocess.run(["gh", "release", "view", RELEASE_TAG, "-R", REPO], capture_output=True, text=True)
    if chk.returncode != 0:
        subprocess.check_call([
            "gh", "release", "create", RELEASE_TAG,
            "-R", REPO,
            "--title", "Istiqlal Arabi Video Mirror Cache",
            "--notes", "Automated MP4 mirror cache for Shadayi Turkistan 3/day video translation & dubbing pipeline.",
        ])

    # Load existing assets & manifest
    rel_json = json.loads(subprocess.check_output(["gh", "release", "view", RELEASE_TAG, "-R", REPO, "--json", "assets"], text=True))
    existing_assets = {a["name"]: a["url"] for a in (rel_json.get("assets") or [])}

    manifest = {"updated_at": "", "videos": {}}
    if "videos_manifest.json" in existing_assets:
        try:
            raw_m = fetch_text(f"https://github.com/{REPO}/releases/download/{RELEASE_TAG}/videos_manifest.json")
            manifest = json.loads(raw_m)
            if not isinstance(manifest.get("videos"), dict):
                manifest["videos"] = {}
        except Exception:
            pass

    discovered = discover_all_channel_videos()
    if force_vid and not any(v["id"] == force_vid for v in discovered):
        discovered.insert(0, {"id": force_vid, "title": "", "description": ""})
    elif force_vid:
        discovered.sort(key=lambda x: 0 if x["id"] == force_vid else 1)

    tmp_dir = tempfile.mkdtemp(prefix="mirror_")
    added = 0
    for item in discovered:
        vid = item["id"]
        asset_name = f"yt_{vid}.mp4"
        if asset_name in existing_assets and vid != force_vid:
            if vid not in manifest["videos"]:
                manifest["videos"][vid] = {
                    "id": vid,
                    "title": item.get("title") or "",
                    "description": item.get("description") or "",
                    "duration": 0.0,
                    "mp4_url": f"https://github.com/{REPO}/releases/download/{RELEASE_TAG}/{asset_name}",
                }
            continue
        if added >= max_new:
            break

        out_mp4 = os.path.join(tmp_dir, asset_name)
        print(f"[{added+1}/{max_new}] Downloading {vid} ...")
        res = download_single_video(vid, out_mp4)
        if res and os.path.exists(out_mp4):
            subprocess.check_call(["gh", "release", "upload", RELEASE_TAG, out_mp4, "--clobber", "-R", REPO])
            manifest["videos"][vid] = {
                "id": vid,
                "title": res.get("title") or item.get("title") or "",
                "description": res.get("description") or item.get("description") or "",
                "duration": round(float(res.get("duration") or 0.0), 1),
                "mp4_url": f"https://github.com/{REPO}/releases/download/{RELEASE_TAG}/{asset_name}",
            }
            print(f"  Uploaded {asset_name} ({os.path.getsize(out_mp4)} bytes, dur={res.get('duration')}s)")
            os.remove(out_mp4)
            added += 1
        else:
            print(f"  Could not mirror {vid} on this run.")

    manifest["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    man_path = os.path.join(tmp_dir, "videos_manifest.json")
    with open(man_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    subprocess.check_call(["gh", "release", "upload", RELEASE_TAG, man_path, "--clobber", "-R", REPO])
    print(f"Manifest uploaded! Total mirrored videos: {len(manifest['videos'])} (newly added: {added})")


if __name__ == "__main__":
    main()
