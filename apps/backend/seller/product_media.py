"""Validate replacement images without making server-side requests to user URLs."""
from urllib.parse import urlsplit
import re
from seller.easyboss import Denied
from seller.display_data import media_url

def gallery_urls(platform,urls,existing,secrets):
    if len(set(urls))!=len(urls):
        raise Denied("Foto galeri tidak boleh duplikat.")
    for url in urls:
        if not media_url(url,secrets):
            raise Denied("URL foto tidak valid.")
        if url in existing:
            continue
        parts=urlsplit(url)
        host=parts.hostname or ""
        if platform=="shopee":
            valid=bool(re.fullmatch(r"cf\.shopee\.co\.id",host) and re.fullmatch(r"/file/[A-Za-z0-9_-]+",parts.path))
        else:
            valid=bool(re.fullmatch(r"p[0-9]+-oec-[a-z]+\.ibyteimg\.com",host) and parts.path.startswith("/tos-"))
        if not valid or parts.netloc!=host or parts.fragment:
            raise Denied("Gunakan URL foto resmi CDN marketplace, bukan tautan eksternal.")
    return urls

def sku_image_plan(target,detail,item,old,secrets):
    from copy import deepcopy
    from seller.mcp_read import safe_value
    def require(value):
        if not value:
            raise Denied("Foto dan struktur varian Shopee tidak cocok; muat ulang.")
    require(set(old)=={"standardiseTierVariation"})
    tiers=old["standardiseTierVariation"]
    live=detail.get("standardiseTierVariation")
    require(isinstance(tiers,list) and isinstance(live,list) and len(tiers)==len(live) and bool(tiers))
    new=deepcopy(old)
    before={}
    after={}
    for i,(tier,current) in enumerate(zip(tiers,live)):
        require(isinstance(tier,dict) and isinstance(current,dict) and set(tier)=={"variationId","variationName","variationGroupId","variationOptionList"})
        require(str(tier["variationId"])==str(current.get("variationId")) and str(tier["variationGroupId"])==str(current.get("variationGroupId")) and tier["variationName"]==current.get("variationName"))
        opts=tier["variationOptionList"]
        liveopts=current.get("variationOptionList")
        require(isinstance(opts,list) and isinstance(liveopts,list) and len(opts)==len(liveopts) and bool(opts))
        for j,(opt,cur) in enumerate(zip(opts,liveopts)):
            require(isinstance(opt,dict) and isinstance(cur,dict) and set(opt) in ({"variationOptionId","variationOptionName","imageId","imageUrl"},{"variationOptionId","variationOptionName","imageUrl"}))
            require(str(opt["variationOptionId"])==str(cur.get("variationOptionId")) and opt["variationOptionName"]==cur.get("variationOptionName"))
            url=opt.get("imageUrl") or ""
            require(url==(cur.get("imageUrl") or "") and (opt.get("imageId") or "")==(cur.get("imageId") or ""))
            require(not url or bool(media_url(url,secrets)))
            key=f"{i}:{j} {tier['variationName']} / {opt['variationOptionName']}"
            before[key]=url
            dest=new["standardiseTierVariation"][i]["variationOptionList"][j]
            if [i,j]==target.variation_option:
                chosen=target.variation_image
                if chosen:
                    gallery_urls("shopee",[chosen],[],secrets)
                    dest.update(imageUrl=chosen,imageId=urlsplit(chosen).path.removeprefix("/file/"))
                else:
                    dest["imageUrl"]=""
                    dest.pop("imageId",None)
                after[key]=chosen
            else:
                after[key]=url
                if not url:dest.pop("imageId",None);dest["imageUrl"]=""
    i,j=target.variation_option
    require(i==0 and 0<=j<len(tiers[0]["variationOptionList"]))
    meta={k:safe_value(item.get(k),secrets) for k in ("title","site","itemNum","weight","cid","shopName","isCb","salePropType")}
    require(all(isinstance(v,str) and (v or k=="itemNum") for k,v in meta.items()))
    require(meta["title"]==detail.get("itemName") and meta["cid"]==str(detail.get("categoryId")) and meta["salePropType"]=="multiple")
    meta["picUrl"]=media_url(item.get("picUrl"),secrets)
    require(bool(meta["picUrl"]))
    meta["newTitle"]=meta["title"]
    return before,after,new,meta

def upload(broker,cookies,target):
    from base64 import b64decode
    from binascii import Error
    from seller.mcp_read import request_json
    if target.platform not in ("shopee","tiktok"):
        raise Denied("Unggah foto langsung belum tersedia untuk Lazada.")
    try:
        image=b64decode(target.image_base64,validate=True)
    except (ValueError,Error):
        raise Denied("Berkas foto tidak valid.") from None
    png=target.mime_type=="image/png"
    if not image or len(image)>3*1024*1024 or not (image.startswith(b"\x89PNG\r\n\x1a\n") if png else image.startswith(b"\xff\xd8\xff")):
        raise Denied("Gunakan JPG atau PNG valid maksimal 3 MB.")
    fields={"shopId":target.store_id,"platform":target.platform,"uploadType":"file"}
    if target.platform=="tiktok":
        fields["imgScene"]="1"
    response=request_json(broker,cookies,"POST",f"/api/platform/{target.platform}/media/image/imageUpload",fields,
                          files={"uploadImgFile":("product.png" if png else "product.jpg",image,target.mime_type)})
    url=response.get("newImageUrl") or response.get("picturePath")
    if response.get("result")!="success" or not isinstance(url,str):
        raise Denied("Marketplace menolak unggahan atau tidak mengembalikan URL foto.")
    return gallery_urls(target.platform,[url],[],[c["value"] for c in cookies])[0]
