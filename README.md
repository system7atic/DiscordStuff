# DiscordStuff

Personal automation that watches external sources and alerts you through Discord. Built so the alerting channel and the individual watchers are decoupled: Discord is a `Notifier` implementation (see `src/discordstuff/notifications/`), and each watcher is a `Job` (see `src/discordstuff/jobs/`) that can be turned on or off via config, independent of the others.

See `CONTEXT.md` for the glossary (Notifier, Job, Theatre, Bookable, etc.).

## Architecture

```
src/discordstuff/
├── config.py            # env-driven, immutable Config
├── main.py               # entrypoint: wires everything together
├── job_registry.py       # every Job's builder, keyed by its name; checks ENABLED_JOBS
├── clock.py              # the real clock, for Jobs that take one
├── scheduler.py          # generic JobScheduler — one loop per enabled job, each on its own interval
├── notifications/
│   ├── base.py           # Notifier protocol (the "black box")
│   └── discord/
│       ├── client.py     # barebones discord.Client + command tree wrapper, channel lookup
│       ├── builder.py    # builds a client and registers commands onto it
│       ├── commands.py   # slash command definitions
│       ├── constants.py  # fabricated sample data for /test-bookable-movies
│       ├── messages.py   # mention/embed/layout rendering
│       └── notifier.py   # DiscordNotifier
├── jobs/
│   ├── base.py           # Job protocol
│   ├── cineplex/         # first Job: Cineplex ticket-availability alerts
│   │   ├── client.py          # Cineplex API wrapper
│   │   ├── bookable_movies.py # movie/batch domain types, grouping logic + per-theatre listing
│   │   └── job.py
│   ├── letterboxd/       # second Job: followed members' Letterboxd diary activity
│   │   ├── client.py, feed.py # RSS fetching and parsing
│   │   ├── dedupe.py          # what counts as Activity
│   │   ├── job.py             # polling, follow, refresh (+ health.py, rate_limits.py)
│   │   ├── setup.py           # builds the job and registers its commands
│   │   └── discord/           # its own cards, publisher and slash commands
│   └── japan_flights/    # third Job: Vancouver to Japan flight deals on RFD and YVR Deals
│       ├── client.py, feeds.py # Atom feed fetching and parsing (+ atom.py, the only ElementTree user)
│       ├── sites/              # SITE_PROFILES: each Deal site's feed and rules
│       ├── wording.py          # the wording those rules look for
│       ├── job.py              # polling and seeding (+ health.py, posting.py)
│       ├── setup.py            # builds the job and registers its commands
│       └── discord/            # its own cards, publisher and slash commands
├── repository/
│   ├── cineplex/
│   │   ├── bookable_movie_subscribers.py # bookable_movie_subscribers persistence
│   │   └── notified_movies.py            # notified_movies persistence
│   ├── letterboxd/       # followed members, seen entries, Letterboxd subscribers
│   └── japan_flights/    # seeded sites, seen Japan flight deals, Japan flight subscribers
└── db/
    ├── connection.py      # asyncpg pool + migration runner
    └── migrations/
```

Adding a new Job means adding a new package under `jobs/` and adding its builder to `JOB_BUILDERS` in `job_registry.py`, under the Job's `name`. It only needs to accept a `Notifier` in `run()`. The Letterboxd job shows the pattern for a Job with its own Discord messages and commands: they live in its own package, built on the generic `DiscordClient`, so it never depends on another Job's code.

## Running

Two deployments of this project are expected: your own machine, pointed at a test Discord server, for development; and a separate server, pointed at the real Discord server, for prod. Each is a fully independent stack — its own `.env`, its own `db_data` volume, its own bot token/channel.

`ENABLED_JOBS` in `.env` is a comma-separated list, e.g. `cineplex,letterboxd,japan-flights`. Remove a job from it to turn that job off without touching code.

`APP_ENV` in `.env` should be `dev` or `prod` (defaults to `prod` if unset). Dev-only slash commands like `/test-bookable-movies` are only registered when it's `dev`, so they never show up on the real bot.

### Development

Rebuilding the app's Docker image on every code change is slow, so for dev only run Postgres through Docker and run the app bare:

```bash
cp .env.example .env
# fill in .env, but set DATABASE_URL to the host-exposed port:
#   DATABASE_URL=postgresql://discordstuff:discordstuff@localhost:5435/discordstuff

make dev-db   # Postgres only, exposed on localhost:5435
make dev      # pip install -e ".[dev]", then run the app directly, reads .env via python-dotenv
```

`localhost:5435` is also how you'd point pgAdmin (or any DB client) at this project's database — ports 5432–5434 were already taken by other local projects, hence 5435.

### Prod

The prod server pulls the prebuilt image from GHCR instead of building from source, so it only needs `docker-compose.yml` and `.env` (no git clone required):

```bash
cp .env.example .env
# fill in .env — DATABASE_URL stays as the compose default (postgresql://discordstuff:discordstuff@db:5432/discordstuff)
make pull-up
```

To publish a new image after a code change (from your dev machine): `make push`. To deploy that update on the prod server: `make pull-up`. To stop the stack: `make down`.

`make build-up` still works for building the image from local source directly on a host — useful if you don't want to go through GHCR.

## Cineplex job

Tracks which movies become newly bookable at a fixed, small set of watched theatres and posts a Discord message for each one. Runs hourly, filtering out special-event listings and international/subtitled releases so subscribers only hear about things they'd actually want to book. Needs no configuration — the watched theatres, exclusion rules, and notified-movie tracking all live under `src/discordstuff/jobs/cineplex/`. While the job is enabled, `/get-bookable-movies` posts a theatre's current list on demand, without affecting alerts.

## Letterboxd job

Posts new diary activity from a server-wide list of followed Letterboxd members: new diary entries, rewatches, and reviews added to existing entries. It polls each member's public RSS feed every `LETTERBOXD_INTERVAL_SECONDS` (default 1800), and is entirely separate from the Cineplex job, so it can be turned on or off without affecting it.

- `/follow-letterboxd-member <username> <@user>` follows a Letterboxd member and links them to their Discord user (up to 25); `/unfollow-letterboxd-member <@user>` undoes it. Only the Discord users in `ADMIN_LIST` can run them. Everyone can see them; anyone else who tries gets a private "only the bot's admins" reply. Each Discord user is linked to at most one Letterboxd member, and each member to one Discord user. Following is silent: only entries logged afterwards are posted.
- `/subscribe-letterboxd` and `/unsubscribe-letterboxd` opt in or out of being @mentioned on every post. Activity is posted whether or not anyone's subscribed.
- `/followed-letterboxd-members` lists who's followed and their linked member, marking anyone whose feed has gone missing.
- `/refresh-letterboxd <@user>` checks one member now and posts anything new, instead of waiting for the next poll. Its Letterboxd requests share a limit of 100 a minute across the server with `/film`, only to stop a runaway script.
- `/letterboxd-user <@user>` links that Discord user's Letterboxd profile, which Discord shows as a preview. Only works for linked Followed members.
- `/film <title> [year]` links a film's Letterboxd page, which Discord previews. Letterboxd's own search blocks bots, so the title goes to OMDb for the film's IMDb ID, and Letterboxd's `/imdb/<id>/` address leads to the page. An exact title wins ("Dune" is the 2021 film; add `1984` for the original), then up to 3 of OMDb's search results, which also takes part of a title. Each Letterboxd request counts against the same 100-a-minute limit as `/refresh-letterboxd`. Only registered when `OMDB_API_KEY` is set. If lookups fail 3 times in a row (a bad or expired key, OMDb's daily limit, or Letterboxd blocking the bot), `ALERT_LIST` is DMed once, and again when they work.
- `/test-letterboxd` (dev only) previews the card layout with fabricated data.

Each card is headed with the linked member's server nickname ("Alex watched"), falling back to their Letterboxd display name if they've left the server or the lookup fails.

Easter egg: some members rate everything five stars, which says nothing about the film. Their cards get a second opinion: a snarky remark (shuffled so none repeats until all have been used) and what everyone else rated it, one site per line: Letterboxd's average, a link to the film's IMDb page, and IMDb, Rotten Tomatoes and Metacritic scores via OMDb when `OMDB_API_KEY` is set. Lookups are skipped while Letterboxd has asked the bot to slow down, and are dropped after 30 seconds. The members are listed in `SECOND_OPINION_MEMBERS` and the remarks live in `jobs/letterboxd/second_opinion/remarks.py`. A lookup that fails only costs the card its second opinion, never the post.

Feed failures are DMed to `ALERT_LIST`: once when a member's feed returns 404, and once after 3 failed polls in a row, with a follow-up when it recovers. Every member is polled every cycle, so one broken feed never stops the rest. If every fetch in a cycle fails, that's one "Letterboxd is failing for every member" DM rather than one per member. A post Discord refuses outright is skipped and DMed rather than retried forever.

## Japan flights job

Posts new round-trip flight deals from Vancouver to Japan from two sites, every `JAPAN_FLIGHTS_INTERVAL_SECONDS` (default 1800). A sale from all of B.C. or Western Canada counts, since it includes Vancouver; one from only Victoria or another airport doesn't. Entirely separate from the other jobs. Each site's rules live in their own module under `jobs/japan_flights/sites/`.

- **RedFlagDeals:** reads the Atom feed of new Hot Deals posts (`/feed/forum/9`). RFD has no usable tags, so the wording decides:
  - The title has to be about flying (an airline, "flights", "return", "nonstop", an airport code, …), and neither the title nor the post's text may say it's one way only. A title about hotels, an eSIM, a JR Pass or the like only counts if it also says "flight" or "airfare" ("flight + hotel"). "Fly" alone only counts beside a price ("Fly Vancouver to Tokyo from $699").
  - Then either the title names somewhere in Japan (Tokyo, Osaka, Hiroshima, NRT, "yvr-kix", …) and leaves from Vancouver, or it's a "Vancouver to Asia" sale whose text names Japan (and not "Not Japan"). An airline's name, like Japan Airlines, doesn't count as naming Japan.
  - Leaving from Vancouver means the title names Vancouver or YVR, or a sale from all of B.C. or Western Canada. A title naming only somewhere else ("Calgary to Tokyo", "Victoria, B.C. to Tokyo") doesn't count, even if the text mentions Vancouver. A title naming nowhere in Canada counts if the text says the flights leave Vancouver ("from Vancouver", "YVR to"), and not "not from Vancouver" or "Vancouver to Tokyo is excluded".
  - A title written as a route the other way, like "Tokyo to Vancouver" or "NRT-YVR", doesn't count. Vancouver named after Japan otherwise still counts, since sales often list where they leave from last ("Tokyo flights from Calgary/Vancouver", "Tokyo $679 return (YVR, YYC)").
  - The feed only holds the latest 15 posts, about 8 hours' worth, so keep the interval well under that.
- **YVR Deals:** reads its Atom feed (`/atom/1`), where every post is tagged with its origin and destinations. A post counts when it's tagged `japan` and `vancouver` or `yvr`, and nothing in it says one way only.

Both are read with an honest User-Agent, which both sites' robots.txt allow. Redirects aren't followed, and nothing is done to get around a site refusing the bot.

- `/subscribe-japan-flights` and `/unsubscribe-japan-flights` opt in or out of being @mentioned on every Japan flight deal. They're posted whether or not anyone's subscribed. The mentions go on the first message Discord accepts.
- `/test-japan-flights` (dev only) previews the card layout with sample Japan flight deals.

Turning the job on doesn't post what's already there: the first time it reads each site, it records that site's current Japan flight deals silently, and nothing published before that read is ever posted. So neither a fresh start nor a change to what counts as a Japan flight deal can post old ones.

Failures are DMed to `ALERT_LIST`, and one site failing never stops the other:

- A site blocking the bot (a 401 or 403, or a redirect to another host, such as RFD's paid bot-access service, tollbit) is DMed straight away, explaining what happened and what that site is known to do with bots.
- A block is explained even if the site was already reported as failing for another reason.
- Any other failure, a 429 included, is DMed once it has happened 3 polls in a row. That includes a feed none of whose posts can be read (the site has likely changed its format), and an unexpected error in the bot's own code.
- Either way, there's a follow-up DM when the site works again.
- A 429 skips that site until its Retry-After (seconds or a date) has passed: 30 minutes if it gives none or one that can't be read, 6 hours at most. No DM until the 3rd in a row.
- If a site's feed no longer reaches back to the last time it was read (the bot was off, or the site failed, for longer than the feed covers), deals may have been missed. That's DMed once, with a link to browse the site's Japan flight deals by hand.
- Japan flight deals Discord refuses outright are skipped rather than retried forever, with one DM listing them all.
- If posting fails any other way (Discord or the database is down), the failure DM says how many Japan flight deals went out first, and the rest retry next poll. A site isn't marked read until its Japan flight deals are posted, so if the failure lasts longer than its feed reaches back, the missed-deal DM still goes out.
- If the database fails while checking one site, the other site is still checked and its Japan flight deals posted, and the failure is DMed afterwards.

## Development

```bash
pip install -e ".[dev]"
pytest
```
