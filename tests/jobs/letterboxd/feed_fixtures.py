"""Hand-written Letterboxd RSS fixtures, shaped like the real feed (checked on a
test account on 2026-11-29) but with made-up members and entries."""

POSTER_URL = "https://a.ltrbxd.com/resized/film-poster/example-0-600-0-900-crop.jpg"


def feed(*items: str) -> bytes:
    return f"""<?xml version='1.0' encoding='utf-8'?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"
     xmlns:dc="http://purl.org/dc/elements/1.1/"
     xmlns:letterboxd="https://letterboxd.com" xmlns:tmdb="https://themoviedb.org">
  <channel>
    <title>Letterboxd - Alex Example</title>
    <link>https://letterboxd.com/alexexample/</link>
    <description>Letterboxd - Alex Example</description>
    {"".join(items)}
  </channel>
</rss>""".encode()


def diary_item(
    entry_id: int = 1001,
    kind: str = "watch",
    film_title: str = "Past Lives",
    film_year: str | None = "2023",
    rating: str | None = "4.5",
    rewatch: str = "No",
    like: str = "No",
    watched_date: str | None = "2026-11-29",
    poster: bool = True,
    body: str = "Watched on Sunday November 29, 2026.",
    pub_date: str = "Mon, 30 Nov 2026 11:36:44 +1300",
    creator: str = "Alex Example",
    slug: str = "past-lives",
) -> str:
    optional = ""
    if film_year is not None:
        optional += f"<letterboxd:filmYear>{film_year}</letterboxd:filmYear>"
    if rating is not None:
        optional += f"<letterboxd:memberRating>{rating}</letterboxd:memberRating>"
    if watched_date is not None:
        optional += f"<letterboxd:watchedDate>{watched_date}</letterboxd:watchedDate>"
    image = f'<p><img src="{POSTER_URL}"/></p> ' if poster else ""
    return f"""
    <item>
      <title>{film_title}, {film_year}</title>
      <link>https://letterboxd.com/alexexample/film/{slug}/</link>
      <guid isPermaLink="false">letterboxd-{kind}-{entry_id}</guid>
      <pubDate>{pub_date}</pubDate>
      <letterboxd:filmTitle>{film_title}</letterboxd:filmTitle>
      <letterboxd:rewatch>{rewatch}</letterboxd:rewatch>
      <letterboxd:memberLike>{like}</letterboxd:memberLike>
      {optional}
      <description><![CDATA[ {image}<p>{body}</p> ]]></description>
      <dc:creator>{creator}</dc:creator>
    </item>"""


def list_item(list_id: int = 5001) -> str:
    return f"""
    <item>
      <title>Favourite films</title>
      <link>https://letterboxd.com/alexexample/list/favourite-films/</link>
      <guid isPermaLink="false">letterboxd-list-{list_id}</guid>
      <pubDate>Sun, 29 Nov 2026 10:00:00 +1300</pubDate>
      <description><![CDATA[ <p>A list.</p> ]]></description>
      <dc:creator>Alex Example</dc:creator>
    </item>"""
