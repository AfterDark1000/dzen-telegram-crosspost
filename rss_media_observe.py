#!/usr/bin/env python3
"""Read-only RSS media observations. No posting methods, no delivery state."""
import argparse
import asyncio
import datetime as dt
import hashlib
import io
import json
import os
from pathlib import Path
import re
import urllib.parse as u
import urllib.request as net
from PIL import Image, ImageOps, ImageChops, ImageStat

GROUP = -242308928
SITE = "iipike.ru"
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
LEDGER = Path("rss_media_observations.json")
MAX_IMAGE = 12_000_000
Image.MAX_IMAGE_PIXELS = 30_000_000

def host(url):
    p = u.urlsplit(url)
    if p.scheme != "https" or not p.hostname or p.username or p.password or p.port not in (None, 443):
        raise ValueError("Invalid HTTPS URL")
    return p.hostname.lower()

def domain(h, domains):
    return any(h == d or h.endswith("." + d) for d in domains)

def cdn(url, platform):
    try:
        h = host(url)
        p = u.urlsplit(url)
        if platform == "dzen":
            # Stored Dzen document images only; do not trust generic proxies,
            # arbitrary Yandex hosts, or externally hosted image URLs.
            return h in {"avatars.dzeninfra.ru", "avatars.mds.yandex.net", "avatars.mds.yandex.ru"} and bool(
                re.fullmatch(r"/get-zen_doc/[A-Za-z0-9_./-]+", p.path)) and not p.query
        return domain(h, ("userapi.com", "vkuseraudio.net"))
    except (ValueError, TypeError, AttributeError):
        return False

class NoRedirect(net.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def image_bytes(url, platform):
    if not cdn(url, platform):
        raise ValueError("Not an independent platform image URL")
    req = net.Request(url, headers={"User-Agent":"HPII RSS media verification/1.0"})
    with net.build_opener(NoRedirect()).open(req, timeout=15) as response:
        if not response.headers.get("Content-Type","").lower().startswith("image/"):
            raise ValueError("Not image response")
        data = response.read(MAX_IMAGE+1)
    if not data or len(data)>MAX_IMAGE:
        raise ValueError("Image too large or empty")
    return data

def matches_image(local, remote):
    """Require near pixel identity after scale; never use a hash-only likeness."""
    try:
        with Image.open(io.BytesIO(local)) as a, Image.open(io.BytesIO(remote)) as b:
            a, b = [ImageOps.exif_transpose(x).convert("RGB") for x in (a,b)]
            if min(a.width,a.height,b.width,b.height)<300 or abs((a.width/a.height)/(b.width/b.height)-1)>0.015:
                return False
            a,b=[x.resize((128,128),Image.Resampling.LANCZOS) for x in (a,b)]
            if max(ImageStat.Stat(a).stddev)<18:
                return False
            d=ImageChops.difference(a,b)
            stats=ImageStat.Stat(d)
            return max(stats.mean)<=3.5 and all(sum(c[13:])/16384<=0.025 for c in [d.histogram()[i:i+256] for i in (0,256,512)])
    except (OSError, ValueError, Image.DecompressionBombError):
        return False

def site_slug(url):
    try:
        p=u.urlsplit(url)
        if host(url)!=SITE:
            return None
        m=re.fullmatch(r"/articles/("+SLUG.pattern[:-2]+r")/?",p.path)
        return m[1] if m else None
    except (ValueError,TypeError):
        return None

def vk_observations(posts):
    out={}
    for post in posts:
        if post.get("owner_id")!=GROUP or post.get("copy_history") or post.get("is_deleted") or post.get("postponed_id"):
            continue
        pid=post.get("id")
        if type(pid) is not int or pid<=0:
            continue
        attachments=post.get("attachments") or []
        urls=re.findall(r"https://iipike\.ru/articles/[a-z0-9-]+/?(?:\?[^\s<]*)?",post.get("text") or "")
        urls += [a.get("link",{}).get("url","") for a in attachments if a.get("type")=="link"]
        slugs={s for url in urls if (s:=site_slug(url))}
        if len(slugs)!=1:
            continue
        slug=next(iter(slugs))
        # A link-preview thumbnail is insufficient. Require an attached
        # photograph owned by this community.
        for a in attachments:
            if a.get("type")!="photo":
                continue
            photo=a.get("photo",{})
            if photo.get("owner_id")!=GROUP or type(photo.get("id")) is not int:
                continue
            sizes=[s for s in photo.get("sizes",[]) if cdn(s.get("url",""),"vk") and min(s.get("width",0),s.get("height",0))>=300]
            if sizes:
                best=max(sizes,key=lambda s:s["width"]*s["height"])
                out.setdefault(slug,[]).append(("https://vk.com/wall"+str(GROUP)+"_"+str(pid),best["url"]))
    return out

def vk_posts(token):
    if not token:
        raise RuntimeError("VK_SERVICE_KEY not configured; unverified VK images retained")
    result=[]
    for offset in range(0,300,100):
        payload=u.urlencode({"access_token":token,"v":"5.199","owner_id":GROUP,"count":100,"offset":offset,"filter":"owner"}).encode()
        req=net.Request("https://api.vk.com/method/wall.get",data=payload)
        with net.build_opener(NoRedirect()).open(req,timeout=25) as res:
            doc=json.load(res)
        if "error" in doc:
            raise RuntimeError("VK wall.get denied: code "+str(doc["error"].get("error_code")))
        items=doc["response"]["items"]
        result.extend(items)
        if len(items)<100:
            break
    return result

def dzen_observations(rows, articles):
    # Only observed publications from our channel + the already verified
    # permanent counterpart in the site index. No headline-only matching.
    by_url={r.get("site_first_dzen_url"):r["id"] for r in rows if r.get("site_first_dzen_id") and r.get("site_first_dzen_url")}
    out={}
    for item in articles:
        url=item.get("url")
        slug=by_url.get(url)
        image=item.get("image")
        if slug and cdn(image,"dzen"):
            out.setdefault(slug,[]).append((url,image))
    return out

def collect(site, ledger, *, vk, dzen, now, fetch=image_bytes):
    rows=json.loads((site/"news.json").read_text(encoding="utf-8"))
    if ledger.get("schema_version")!=1 or not isinstance(ledger.get("items"),list):
        raise ValueError("Bad evidence registry")
    existing={x["path"]:x for x in ledger["items"]}
    added=0
    for platform, obs in (("vk",vk),("dzen",dzen)):
        for row in rows:
            slug=row.get("id","")
            if not SLUG.fullmatch(slug) or row.get("url")!="articles/"+slug+"/":
                continue
            if slug not in obs:
                continue
            rel="assets/vk/"+slug+".jpg" if platform=="vk" else "assets/dzen/"+slug+"/cover.jpg"
            p=site/rel
            if not p.is_file() or p.is_symlink():
                continue
            local=p.read_bytes()
            digest=hashlib.sha256(local).hexdigest()
            if existing.get(rel,{}).get("sha256")==digest:
                continue
            for post,image in obs[slug][:3]:
                try:
                    if not matches_image(local,fetch(image,platform)):
                        continue
                except (OSError,ValueError):
                    continue
                existing[rel]={"path":rel,"sha256":digest,"confirmed_at_utc":now,
                    "publication_url":post,"platform_image_url":image,
                    "evidence":"automatic_verified_platform_copy"}
                added+=1
                break
    return {"schema_version":1,"items":sorted(existing.values(),key=lambda r:r["path"])}, added

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--site",type=Path,required=True)
    p.add_argument("--check-only",action="store_true")
    args=p.parse_args()
    site=args.site
    rows=json.loads((site/"news.json").read_text(encoding="utf-8"))
    old=json.loads(LEDGER.read_text(encoding="utf-8"))
    vk,dzen={},{}
    errors=[]
    try:
        vk=vk_observations(vk_posts(os.environ.get("VK_SERVICE_KEY","").strip()))
        print("VK observed site posts with community photos:",len(vk))
    except Exception as e:
        print("VK observation unavailable:",type(e).__name__)
        if isinstance(e,RuntimeError): print(str(e))
        errors.append("VK")
    try:
        from crosspost import fetch_articles
        dzen=dzen_observations(rows,asyncio.run(fetch_articles()))
        print("Dzen observed verified counterparts with document cover:",len(dzen))
    except Exception as e:
        print("Dzen observation unavailable:",type(e).__name__)
        errors.append("Dzen")
    now=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    new,count=collect(site,old,vk=vk,dzen=dzen,now=now)
    print("NEW_CONFIRMED_COVERS:",count,"TOTAL:",len(new["items"]),"UNAVAILABLE:",",".join(errors) or "none")
    if not args.check_only and new!=old:
        LEDGER.write_text(json.dumps(new,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    if errors:
        print("::warning::Missing platform access: unverified images retained")

if __name__=="__main__":
    main()
