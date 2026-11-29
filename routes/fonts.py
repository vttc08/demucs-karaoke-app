"""Serve Google Fonts for the authenticated stage page."""

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from routes.auth import require_admin_user
from services import font_cache

router = APIRouter(
    prefix="/api/fonts", tags=["fonts"], dependencies=[Depends(require_admin_user)]
)


@router.get("/css")
def get_font_css(family: str = Query(min_length=1, max_length=300)):
    try:
        css = font_cache.get_stylesheet(family)
    except font_cache.FontUnavailable as exc:
        raise HTTPException(status_code=502, detail="Font stylesheet unavailable") from exc
    return Response(css, media_type="text/css")


@router.get("/files/{asset:path}")
def get_font_file(asset: str):
    if not font_cache.FONT_PATH.fullmatch(asset):
        raise HTTPException(status_code=404, detail="Font file not found")
    try:
        font = font_cache.get_font(asset)
    except font_cache.FontUnavailable as exc:
        raise HTTPException(status_code=502, detail="Font file unavailable") from exc
    return Response(
        font,
        media_type="font/woff2",
        headers={"Cache-Control": "private, max-age=31536000, immutable"},
    )
