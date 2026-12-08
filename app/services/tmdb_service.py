import httpx
from flask import current_app


ATTRIBUTION = (
    "This product uses the TMDB API but is not endorsed or certified by TMDB."
)


class MetadataProviderUnavailable(Exception):
    pass


def search_tmdb_movies(query):
    access_token = current_app.config.get("TMDB_ACCESS_TOKEN")
    if not access_token:
        raise MetadataProviderUnavailable("TMDB access token is not configured.")

    try:
        response = httpx.get(
            "https://api.themoviedb.org/3/search/movie",
            headers={"Authorization": f"Bearer {access_token}"},
            params={
                "query": query,
                "include_adult": "false",
                "language": "en-US",
                "page": 1,
            },
            timeout=8.0,
        )
    except httpx.RequestError as exc:
        raise MetadataProviderUnavailable("TMDB request failed.") from exc

    if response.status_code == 429 or response.is_server_error:
        raise MetadataProviderUnavailable("TMDB is temporarily unavailable.")
    if not response.is_success:
        raise MetadataProviderUnavailable("TMDB request failed.")

    try:
        payload = response.json()
    except ValueError as exc:
        raise MetadataProviderUnavailable(
            "TMDB returned an invalid response."
        ) from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise MetadataProviderUnavailable("TMDB returned an invalid response.")

    results = []
    for item in payload["results"][:20]:
        if not isinstance(item, dict) or not isinstance(item.get("id"), int):
            continue
        poster_path = item.get("poster_path")
        backdrop_path = item.get("backdrop_path")
        results.append(
            {
                "tmdb_id": item["id"],
                "title": item.get("title") or "",
                "original_title": item.get("original_title") or "",
                "overview": item.get("overview") or "",
                "release_date": item.get("release_date") or None,
                "poster_url": (
                    f"https://image.tmdb.org/t/p/w500{poster_path}"
                    if poster_path
                    else None
                ),
                "banner_url": (
                    f"https://image.tmdb.org/t/p/w1280{backdrop_path}"
                    if backdrop_path
                    else None
                ),
                "popularity": item.get("popularity", 0),
                "vote_average": item.get("vote_average", 0),
            }
        )

    return results
