# CorpTools

[![CI](https://github.com/pvyParts/allianceauth-corp-tools/actions/workflows/main.yml/badge.svg?branch=master)](https://github.com/pvyParts/allianceauth-corp-tools/actions/workflows/main.yml) [![PyPI version](https://badge.fury.io/py/allianceauth-corptools.svg)](https://badge.fury.io/py/allianceauth-corptools) ![Discord](https://img.shields.io/discord/399006117012832262?label=Support%20Server)

**This integration build targets Alliance Auth 5.5 and later in the 5.x and 6.x series with django-esi 10 or later.**

### Lightweight Toolbox of Bits and bobs for today's EVE Group on the go!

This module is the core of the CorpTools Ecosystem, this includes;

- [Invoices](https://github.com/Solar-Helix-Independent-Transport/allianceauth-invoice-manager): Automatic tracking of payments made to a holding wallet.
- [Moons](https://github.com/pvyParts/allianceauth-corp-tools-moons): Moon Mining tracking and Tax system.
- [Indy Dash](https://github.com/pvyParts/allianceauth-corp-tools-indy-dash): What Industrial structures have what rigs and where are they.
- [Pinger](https://github.com/Solar-Helix-Independent-Transport/allianceauth-corp-tools-pinger): High performance pings from the notification endpoint, using the data available from character audit.

Included "Bits and Bobs":

- Modular Character Audit with selectable scopes. (See Settings section below.)
  - Assets
  - Clones
    - Implants
  - Contacts
  - Contracts
  - Corporation History
  - Character groups (Characters → Grouping of character): account owners can create up to 50 named groups, with searchable character membership. Names are unique within the account and limited to 60 characters. Group display is available in Skill List Checks, Skill Queues, and Status; unassigned characters remain under Ungrouped. Authorized auditors can view groups, but only the owner can edit them.
  - Location and Active Ship
  - Loyalty Points
  - Markets
  - Mining Ledger
  - Notifications
  - Roles
  - Skills
    - List
    - Queue
    - Audit/Export
  - Standings
  - Wallet
    - Activity Analysis
  - At a Glance of all above data across all characters on a members
- Corp Audit
  - Wallets
  - Structures
    - Fuel Dashboard
    - Skyhook Dashboard
    - Metenox Dashboard
    - Jump Bridge Dashboard
    - Sov Dashboard
  - Assets
- Alliance Audit
  - Corporation registration, character coverage and inactive or missing audits
- [Sec Group](https://github.com/Solar-Helix-Independent-Transport/allianceauth-secure-groups) Filters
  - Assets
    - Location
    - Type
    - Group
  - Audit Fully Loaded
  - Corporate Roles
  - Corporate Title
  - Highest SP on Account
  - Home Station / Death Clone Location
  - Jump Clone Location
  - Last Login
  - Main time in corp
  - Skill List
  - Current Ship

## Contributors

Thankyou to all our [contributors](https://github.com/Solar-Helix-Independent-Transport/allianceauth-corp-tools/graphs/contributors)!

Please consider helping with [Translations](https://app.transifex.com/alliance-auth/allianceauth-corp-tools/dashboard/)!

![contributors](https://contrib.rocks/image?repo=Solar-Helix-Independent-Transport/allianceauth-corp-tools)

## Installation

### Testing the Alliance Auth 6 upgrade

Use Python 3.12–3.14 for the integration test. Pin `allianceauth==6.0.0a2` explicitly in a separate environment. Auth 6.0.0a2 requires Django 6.1 and `django-celery-beat-next==2.10`. The latter provides the same Django app as the older `django-celery-beat`. Install only the distribution required by the selected Auth version. The current SDE releases require Python below 3.15.

For Auth 6, use `django-eveonline-sde==2.0.0` with `django-modeltranslation>=0.20.6,<0.21` as tested here. SDE 0.2.0 pins an older modeltranslation version that fails when saving existing translated models on Django 6.1.

1. Back up the database and rehearse on a copy. Apply outstanding migrations on Auth 5 first. Auth 5.7.1 provides `python manage.py aa_v6_db_integrity_checks` for preflight checks.
2. Check that every installed app supports Auth 6. In particular, the optional `allianceauth-securegroups==0.10.2` still references removed `eveonline` migrations and blocks migration when enabled.
3. Install this build and run `python manage.py migrate` for all apps. Auth migrates the EVE primary keys and updates existing relations, including CorpTools audits, character groups and filters. No manual ID conversion is needed. This build updates migration dependencies without adding schema changes beyond CorpTools migration `0151`.
4. Run `python manage.py collectstatic --noinput` to refresh the bundled UI.

Upgrading from `3.5.1.post1` also applies ten CorpTools migrations after `0137`. Allow time for the industry job indexes in `0147`. Review new audit, tracking and dashboard permissions. For character tracking, configure the periodic task as described [below](#character-tracking). Reauthorize corporation tokens missing the mandatory member tracking or industry job scopes.

For local regression tests with Redis available, use `tox -e py-aa56,py-aa57,py-aa6` for Auth 5.6.0, 5.7.1 and 6.0.0a2 respectively.

### Bare Metal

1. Install the application `pip install -U allianceauth-corptools`
2. Add `'eve_sde',` to your `INSTALLED_APPS` in your projects `local.py`, if not already done so for another application
3. Add `'corptools',` to your `INSTALLED_APPS` in your projects `local.py`
4. Run migrations, collectstatic and restart auth:
   - `python manage.py migrate eve_sde`
   - `python manage.py esde_load_sde`
   - `python manage.py migrate corptools`
   - `python manage.py collectstatic`
5. Run the corp tools setup managemnt command `python manage.py ct_setup`
6. Continue with the Common section

### Docker

1. add the application to your `conf/requirments.txt` `allianceauth-corptools==3.5.1`
2. Add `'eve_sde',` to your `INSTALLED_APPS` in your projects `conf/local.py`, if not already done so for another application
3. Add `'corptools',` to your `INSTALLED_APPS` in your projects `conf/local.py`
4. Build auth, and restart your containers
5. enter a container `docker compose exec allianceauth_gunicorn bash` and run migrations, collectstatic, and configure corptools.
   - `auth migrate eve_sde`
   - `auth esde_load_sde`
   - `auth migrate corptools`
   - `auth collectstatic`
   - `auth ct_setup`
6. Continue with the Common section

### Common

1. Setup your perms as documented below
2. Add characters and corp tokens as required.

## Usage

### Legacy item and price imports

These commands read the local EVE SDE. Load it first with `python manage.py esde_load_sde`.

- `python manage.py ct_import_cat 4 6 --inline` refreshes the legacy CorpTools categories, groups, item types and dogma attributes for materials and ships. Supply any category IDs you need. Omit `--inline` to queue one Celery task per category.
- `python manage.py ct_import_update_prices` updates category 4 prices from Fuzzwork using the weighted average buy price at Jita 4-4. It reads item IDs directly from the SDE and runs independently of `ct_import_cat`.

### Fuel and Skyhook dashboard access

To share a dashboard without giving a group broader Corporation Audit access, run
`python manage.py migrate` after upgrading. Then configure one rule per group and dashboard.

1. In Auth admin, grant the Auth group `corptools.view_fuel_dashboard`,
   `corptools.view_skyhook_dashboard`, or both. Save the group.
2. Go to **Corp Tools → Dashboard access rules → Add dashboard access rule**.
   Choose the group and the matching dashboard.
3. Choose one or more audited corporations, or check **All audited corporations**
   to include current and future audits. Save the rule.

For example, give Logistics both permissions and save two rules. Select three
structure owners for Fuel and just the skyhook owner for Skyhooks. Members see
combined totals for the corporations they can access on each page. Skyhook
access also includes **Check silo** for those corporations.

Members without general Corporation Audit access get direct links in the Auth
sidebar. Other users can open these pages under **Corporation Audit → Dashboards**.
The same group must hold the permission and the rule. A direct user permission
alone grants no dashboard data. Removing group membership, the group's permission,
or the rule removes that grant. Empty selections grant nothing.

Grants from multiple groups combine with existing corporation manager, director
and holding corporation structure access. Dashboard rules never extend access
to other Corporation Audit pages or APIs.

### Skyhook Dashboard

Open **Corporation Audit → Dashboards → Skyhooks** or `/audit/corp/dashboard/skyhooks`.
Filter by corporation, region, system or resource, or search for a constellation, planet or skyhook ID.
Totals include all matching rows across pages.

Set **Projection (days)** to any positive whole number. The default is 30 days.
The reagent totals and per-planet estimates update in the browser. Resetting filters keeps the chosen duration.
Estimates use each planet's yield and cycle length from local EVE static data. Gross production can exceed
silo capacity over the selected period because the projection assumes continuous operation and regular collection.
Hourly and daily rates, base power, workforce and silo capacities stay fixed when the duration changes.
Planets with missing yield data stay in the table and are excluded from production totals.

**Check silo** shows the secured and unsecured stock reported at the last production cycle alongside each
storage limit. Times are UTC. A dash means the quantity is unknown. A reported zero displays as 0.
Inactive skyhooks are marked. The projection still shows potential production at base yields.

The gas and ice cards total the last reported quantities for the filtered skyhooks across all pages.
Each card shows how many silos reported stock and how many of those readings are over a day old.
Stale readings are included until they expire. Changing the projection period leaves stock and fill times unchanged.

**Est. full** gives the UTC time each bay could reach capacity. Starting at the last reported cycle,
the estimate [splits production equally between the bays](https://www.eveonline.com/news/view/equinox-update-enhanced-skyhooks)
and rounds up to the next whole production cycle. It assumes no collections, raids or downtime.
**Est. full since** means the estimated time has passed. **Full at last cycle** means the stock reading
itself reached capacity. No future time is projected for an inactive skyhook or a bay missing stock,
capacity or a usable production rate. These calculations use cached data only.

The existing **Corporation Audit Update** schedule uses the **Sov Structures** token (Station Manager or
Director). Keep this schedule enabled and restart the Celery workers when deploying the new task.
No additional periodic schedule or ESI scopes are needed.

- The sovereignty update checks the corporation's skyhook listing about once a day, including empty listings.
- It queues a background detail request for each reagent skyhook without a successful check in the past
  24 hours. Checks are staggered and rate limited per corporation. Power and workforce planets are skipped.
- **Check silo** reuses results less than an hour old across all authorized users. Otherwise it requests
  a check of that silo only. The page checks the local cache while the worker runs. A successful manual
  check also counts toward the next daily refresh.
- Opening, filtering and reloading the dashboard make no ESI calls. Failed silo checks keep the last
  successful result, with a five-minute cooldown for ordinary failures. ESI rate limits use the shared
  retry policy. Listings and stock expire after seven days without a successful check.

If resource data is missing, check that `esde_load_sde` has populated `PlanetResource`.

### Industry Dashboard

Open **Industry Dashboard** in the Alliance Auth sidebar or go to `/audit/r/dash/industry`.
The same page is available under **Member Audit → Industry** and **Corporation Audit → Dashboards**.
It reads the industry jobs, type names and locations already stored locally. No new scopes, tasks or settings are required.
When upgrading, run `python manage.py migrate corptools` to index EVE job IDs on both job tables,
then run `python manage.py collectstatic --noinput` and restart the Auth services.
Allow time for index creation if you have a large history.

Character jobs require `corptools.view_characteraudit` and follow character audit visibility.
Corporation jobs follow corporation manager and director visibility. Holding corporation permissions alone do not grant industry access.
CorpTools checks each source separately, then counts each EVE job ID once. Only a visible corporation record can supply the job's corporation.
The dashboard includes external facilities and retains unresolved IDs.

Choose a period or **All stored history**. The default covers the last 30 UTC dates, including today.
Open jobs stay visible even when they started earlier. Starts and deliveries use their own dates.
An active job past its scheduled end is flagged separately. A delivery without a recorded completion time does not count in the delivery trend.
The successful run total includes only reported results from delivered jobs. Item quantities can differ from runs.

#### Installation costs and facility income

**Recorded job cost** adds the costs stored on matching CorpTools jobs. A recorded zero counts.
Missing values are excluded. The job count beside the subtotal shows how much of the selection it covers.

With [AA Industry Planner](https://github.com/Redone0001/aa-industry-planner) installed on the same Auth site,
viewers with `aa_industry_planner.access_planner` can also see installation estimates. Configure the
facilities, service rates and public data refresh in Planner and load the local EVE SDE. The dashboard uses
the viewer's active, permitted facilities and online services. It never reads Planner jobs, personal plans,
inventory or tokens. Opening the dashboard does not trigger a data refresh.

To estimate income for several structures over a specific period, choose **Installed since…**, enter the
first UTC date and click **Apply**. This mode excludes earlier starts even if a job is still open or was
delivered later. Filter by system, click **Owner tax by facility**, select the relevant sites and apply the
selection. A corporation filter narrows the jobs to that corporation's work. Leave it clear to include other
installers using the same sites. Totals cover all filtered jobs across pages, including every selected status.

Planner reprices manufacturing and reactions at the actual job facility using the blueprint recipe, run count,
adjusted material prices (up to 48 hours old), system index (up to 6 hours old), current fit or manual multiplier,
service tax and SCC surcharge. The viewer's Planner Alpha tax rate applies to every estimate and defaults to zero.
Planner rounds each job individually. **Estimated owner tax** and **CCP / NPC fees** sum to the estimated
installation cost. NPC stations have zero player-owner tax. Material purchases are outside this calculation.

Expand **Current rates only** for skipped-job counts and a job row for individual fees. Unsupported activities,
unavailable facilities, mismatched recipes and missing or stale inputs stay visible with no estimate.
The figures use current rates and visible job history. They cannot verify historical ownership, discounts,
payments or tax receipts. The dashboard does not issue bills.

#### Filters and data freshness

Select a status or a breakdown row to filter the dashboard, or search for a name or ID across all breakdown pages.
Totals and trends include all matching jobs. Jobs and breakdowns have separate page controls.
Expand a job to inspect its source, IDs and timestamps. **Data coverage** shows the range of recorded industry checks for visible audits.
Collection gaps and delayed updates can affect the results. The dashboard can reuse summaries for up to one minute.
Each request checks access again. **Reload** bypasses the cached summary and reads the local data again.
If a summary is already being calculated, wait for it to finish before reloading.
On MariaDB each dashboard read has a 10-second statement limit. Stricter session limits still apply.
If a read times out, select a shorter period. The dashboard never presents a partial summary.

When upgrading from the first dashboard release, close old dashboard tabs and check for long-running
industry queries before starting the migration. Earlier reads can delay index creation while MariaDB
waits for a metadata lock. Restart the web workers with the new code before reopening the dashboard.

### Character Tracking

Run `python manage.py migrate corptools` before configuring tracking.

1. In Django admin, set **Character tracking group** in **Corptools Configuration** to the Alliance Auth group whose characters you want to track. This covers the group's active users and their linked characters that are registered in Member Audit.
2. Grant `corptools.view_character_tracking` to a separate Auth group for viewers. **Character Tracking** appears in their Alliance Auth menu.
3. Run **Create or Update Periodic Tasks** in Corp Tools Admin or run `python manage.py ct_setup`. Celery Beat queues the refresh every minute. Each tracked character needs an ESI token belonging to its Auth owner with the online, location, and ship type scopes. If the scopes are missing, have the owner register the character in Member Audit again with the location module enabled.

The dashboard groups the latest online sightings by solar system and shows each pilot's active ship and last sighting. Search by UTC time or range across all systems, or enter an exact system name or ID. Consecutive matching checks are grouped into a sighting interval. ESI can miss short visits or ship changes between checks, and missed checks leave gaps in the history. Tracking starts with the first successful check. Removing a user from the tracking group stops new collection and keeps the sightings collected while they were enrolled.

If an offline pilot has no location in Character Tracking yet, the refresh asks ESI for the pilot's initial system and ship. When available, these appear under **Last known system** and **Last known ship** in the offline section. History searches use online sightings.

### Corporation membership smart filter

In Django admin, add a **Smart Filter: Corporation Membership**, select one or
more corporations, and attach the filter to a smart group. A user passes if
any of their linked characters currently belongs to a selected corporation.

### Combined smart filters

In Django admin, add a **Smart Filter: Combined Filters** and select existing
Secure Groups filters. Each group can require **All of (AND)** or **Any of
(OR)**. Use **Add group** to nest rules in the same editor.

To configure `(X OR Y) AND Z`, set the outer group to **All of (AND)**, add a
nested **Any of (OR)** group containing X and Y, and add Z directly to the outer
group. Save the combined filter and attach it to the smart group.

### Doctrine fitting smart filter

With Secure Groups, Fittings, and Corp Tools character assets enabled, add a
**Smart Filter: Doctrine Fitting** in Django admin and attach it to a smart group.
Select one fitting or a doctrine to accept any of its fittings. The filter uses
the latest imported character assets across the user's linked characters and
reports the best compliance found on a single assembled ship of the required hull.

Select the fitting sections to check. High, mid, and low slots are enabled by
default. Rigs, subsystems, cargo, and the drone bay are optional. At 50%
compliance, at least half the required items in the selected slot groups must be
fitted. They can occupy any slot number in their required group.

Each required cargo or drone type in the selected bays must also meet the same
quantity threshold. For example, a fit calling for 101 rounds and five drones
requires at least 51 rounds across the ship's cargo holds and three matching
drones in its drone bay. The reported score is the lowest of the fitted item
match rate and each cargo or drone fulfillment rate, rounded down to a whole
percentage.

### Adjusting Automatic Updates

This will show how to setup/modify daily updates.

Currently this is:

- 2 times an hour ( minute 15, and 45) 1/48th of the total character updates, for at worst 1 update per character per day
- Corp update run on all corps hourly at minute 30

1. Got Audit Admin `https://your.url/audit/admin/`
2. Click `Create or Update Periodic Tasks`
3. you can edit the schedules to work more inline with your group as required in auth admin periodic tasks

#### Understanding task retries

- `update_location` shares a limit of 50 lookups per five minutes across workers.
  CorpTools schedules one lookup every six seconds and queues larger batches in
  five-minute windows. A `TaskBucketLimitException` means the local limiter
  delayed a lookup before it reached ESI.
- `update_char_orders` and `update_char_order_history` retry ESI read timeouts
  after 5, 10 and 20 minutes, with up to 60 seconds of random delay each time.
  If one endpoint times out three times in a minute, CorpTools staggers new
  requests to that endpoint by 60–120 seconds for the rest of that minute.
  The other endpoint keeps its own count.

Restart Celery workers after upgrading. No additional periodic task is needed.

## Permissions

There are some basic access perms

Member Audit uses the account's main character to determine access to linked alts.

### Character

| Perm                | Admin Site | Perm                                                                         | Description                                            |
| ------------------- | ---------- | ---------------------------------------------------------------------------- | ------------------------------------------------------ |
| view_characteraudit | nill       | Can view character audit.                                                    | Generic Access perm to show the Member Audit Menu item |
| global_hr           | nill       | Can access other character's data for characters in any corp/alliance/state. | Superuser level access                                 |
| alliance_hr         | nill       | Can access other character's data for own alliance.                          | Alliance only level access                             |
| corp_hr             | nill       | Can access other character's data for own corp.                              | Own Corp restricted level access                       |

#### Group leader audits

Grant `corptools.view_characteraudit` and either or both permissions below to a user, an Auth group, or an Auth state. Each permission gives read-only **Member Audit** access to the main character and linked alts.

| Permission | Account List filter | When access applies |
| ---------- | ------------------- | ------------------- |
| `corptools.view_group_member_audits` | **Members of groups I lead** | The account belongs to at least one group the reviewer leads. |
| `corptools.view_pending_group_applicants` | **Pending applicants only** | The account has a pending join request for at least one group the reviewer leads. |

Set **Group Leaders** or **Group Leader Groups** on each group to review. Alliance Auth recognizes leader group membership assigned by a state-based Auto Groups rule. The Account List includes internal groups with assigned leaders. For groups listed under **Group Management → Group Membership**, open the group and click **Audit** next to a member. The same link appears on join and leave requests when the reviewer can access that account.

Applicant access ends when the last qualifying join request is approved, rejected, or withdrawn. Grant both permissions for continuous access after approval. Membership access ends when the member leaves the last qualifying group or the reviewer stops leading it. Any independent audit permissions still apply.

### Alliance Audit

Open **Alliance Audit** in the sidebar or **Corporation Audit → Dashboards →
Alliance Audit** at `/audit/alliance/`. Run `python manage.py migrate` to create
the permission and `python manage.py collectstatic --noinput` to publish the assets.

In **Admin → CorpTools → CorpTools configuration**, choose **Alliances shown in
Alliance Audit** by name or ticker and save. An empty selection hides the menu
links and makes all rosters unavailable. The selection applies to direct links
and roster refreshes, including for global managers and superusers.

Grant **`corptools.view_alliance_audit`** to the Auth group that should see
Alliance Audit and refresh rosters. This permission is required for both menu
links and direct access. The following permissions determine which alliances
and character statistics the group can see.

| Scope | Roster and registration | Character coverage |
| --- | --- | --- |
| Main character's alliance | `corptools.alliance_corp_manager` | Also grant `corptools.alliance_hr` |
| All selected alliances | `corptools.global_corp_manager` | Also grant `corptools.global_hr` |

Global permissions include the corresponding own-alliance scope. A global
corporation manager with only Alliance HR sees character statistics just for
their own alliance. Corporation-only, director and holding corporation access
do not grant this view.

Select **Unregistered** to find corporations on Alliance Auth's stored roster
that have no CorpTools corporation audit, including corporations with no known
characters. A linked character can also identify a corporation before its
corporation record arrives. **Refresh roster** queues Alliance Auth's normal
EVE alliance update, at most once per alliance every five minutes. Reload
after the job finishes. Use **Register via EVE** with a director from the
intended corporation. Refreshing alone never registers a corporation.

Each linked character with an account main counts once in its own corporation.
The alliance percentage divides total known characters by total EVE members,
excluding corporations whose stored headcount is missing, zero or smaller than
the number known. **Not loading** counts linked characters whose audit is
missing or was last marked inactive. **Fully covered** requires registration,
a positive matching headcount and an active audit for every member. This
reflects stored data and does not check whether a corporation token still works.

### Corporation

In **Corp Audit → At a Glance**, the member count includes visible, linked
characters in the selected corporation even when their main belongs elsewhere.
Member totals also include visible alts of mains in the selected corporation.
Each character counts once per view, so totals for different corporations can
overlap. Corporation access alone does not grant access to personal audit data.

| Perm                    | Admin Site | Perm                                                                         | Description                                                        |
| ----------------------- | ---------- | ---------------------------------------------------------------------------- | ------------------------------------------------------------------ |
| global_corp_manager     | nill       | Can access other character's data for characters in any corp/alliance/state. | Superuser level access                                             |
| alliance_corp_manager   | nill       | Can access other character's data for own alliance.                          | Alliance only level access                                         |
| own_corp_manager        | nill       | Can access other character's data for own corp.                              | Own Corp restricted level access                                   |
| show_if_director        | nill       | Can access all corporations's where character is a director.                 | Can access corporation audit where user has one director character |
| holding_corp_structures | nill       | Can access configured holding corp structure data.                           | Holding Corp Structure data access                                 |
| holding_corp_wallets    | nill       | Can access configured holding corp wallet data.                              | Holding Corp Structure data access                                 |
| holding_corp_assets     | nill       | Can access configured holding corp asset data.                               | Holding Corp Structure data access                                 |

Note: Configure the "Holding Corps" in the `Corptools Configuration` Admin Model. via the auth admin interface.

## Audit access log

Corp Tools logs signed-in visits to Member Audit, Corporation Audit, the Industry Dashboard and the Sovereignty Dashboard, including navigation between tabs. It also logs successful audit data API reads. Page requests can appear even when the data request is denied.

The `extensions.corptools.access_log` logger writes one `INFO` entry per request with the Auth user ID, username, and URL path. Alliance Auth normally writes these to its rotating `log/extensions.log` file. The entries omit query strings and request and response bodies.

```text
event=audit_page user_id=42 username='Reviewer' path='/audit/r/0/account/skills'
event=audit_api user_id=42 username='Reviewer' path='/audit/api/account/0/skills'
```

## Settings

### Modules

Each section of the character audit can be enabled and disabled via settings in your `local.py`

- `True` Enables the module
- `False` Disables the Module

You can also exclude section of hte updates from the "Active" metric, this is handy should you wish to add a module and not have everyone be marked as "Inactive" in the audit module. or if CCP is having issues with part of the ESI. _Looks at Assets_

- `True` Masks the section in the active calculation
- `False` Enforces the section in the active calculation

To assist with auth related tasks we request `publicData` on top of the configured set.

| Module                    | Enable Setting (Default)                | Active Setting (Default)                               | Description                                     | Scopes Requested                                                                                                                   | Note                                  |
| ------------------------- | --------------------------------------- | ------------------------------------------------------ | ----------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------- |
| Assets                    | `CT_CHAR_ASSETS_MODULE` (`True`)        | `CT_CHAR_ACTIVE_IGNORE_ASSETS_MODULE` (`False`)        | Character Assets                                | 'esi-assets.read_assets.v1'                                                                                                        | Fully enabled with a Sec Group Filter |
| Standings                 | `CT_CHAR_STANDINGS_MODULE` (`True`)     | `CT_CHAR_ACTIVE_IGNORE_STANDINGS_MODULE` (`False`)     | Character NPC Standings                         | 'esi-characters.read_standings.v1'                                                                                                 | Fully enabled                         |
| Killmails                 | `CT_CHAR_KILLMAILS_MODULE` (`True`)     | `CT_CHAR_ACTIVE_IGNORE_KILLMAILS_MODULE` (`False`)     | Character Killmails                             | 'esi-killmails.read_killmails.v1'                                                                                                  | Future Version                        |
| Fittings                  | `CT_CHAR_FITTINGS_MODULE` (`True`)      | `CT_CHAR_ACTIVE_IGNORE_FITTINGS_MODULE` (`False`)      | Character Fittings                              | 'esi-fittings.read_fittings.v1'                                                                                                    | Future Version                        |
| Calendar                  | `CT_CHAR_CALENDAR_MODULE` (`True`)      | `CT_CHAR_ACTIVE_IGNORE_CALENDAR_MODULE` (`False`)      | Character Killmails                             | 'esi-calendar.read_calendar_events.v1'                                                                                             | Future Version                        |
| Contacts                  | `CT_CHAR_CONTACTS_MODULE` (`True`)      | `CT_CHAR_ACTIVE_IGNORE_CONTACTS_MODULE` (`False`)      | Character Contacts                              | 'esi-characters.read_contacts.v1'                                                                                                  | Fully enabled                         |
| Notifications             | `CT_CHAR_NOTIFICATIONS_MODULE` (`True`) | `CT_CHAR_ACTIVE_IGNORE_NOTIFICATIONS_MODULE` (`False`) | Character Notifications                         | 'esi-characters.read_notifications.v1'                                                                                             | Fully enabled                         |
| Roles                     | `CT_CHAR_ROLES_MODULE` (`True`)         | `CT_CHAR_ACTIVE_IGNORE_ROLES_MODULE` (`False`)         | Character Roles and Titles                      | 'esi-characters.read_titles.v1', 'esi-characters.read_corporation_roles.v1'                                                        | Fully enabled with a Sec Group Filter |
| Industry                  | `CT_CHAR_INDUSTRY_MODULE` (`True`)      | `CT_CHAR_ACTIVE_IGNORE_INDUSTRY_MODULE` (`False`)      | Character Indy Jobs                             | 'esi-industry.read_character_jobs.v1'                                                                                              | Fully enabled                         |
| Mining                    | `CT_CHAR_MINING_MODULE` (`True`)        | `CT_CHAR_ACTIVE_IGNORE_MINING_MODULE` (`False`)        | Character Mining Ledgers                        | 'esi-industry.read_character_mining.v1'                                                                                            | Future Version                        |
| Wallets/Markets/Contracts | `CT_CHAR_WALLET_MODULE` (`True`)        | `CT_CHAR_ACTIVE_IGNORE_WALLET_MODULE` (`False`)        | Character Wallets, Contracts and Trading/Orders | 'esi-markets.read_character_orders.v1', 'esi-wallet.read_character_wallet.v1', 'esi-contracts.read_character_contracts.v1'         | Fully Enabled                         |
| Skills                    | `CT_CHAR_SKILLS_MODULE` (`True`)        | `CT_CHAR_ACTIVE_IGNORE_SKILLS_MODULE` (`False`)        | Character Skills/Queues and Doctrine Tools      | 'esi-skills.read_skillqueue.v1','esi-skills.read_skills.v1'                                                                        | Fully Enabled with Sec Group Filters  |
| Clones                    | `CT_CHAR_CLONES_MODULE` (`True`)        | `CT_CHAR_ACTIVE_IGNORE_CLONES_MODULE` (`False`)        | Character Medical and Jump Clone Module         | 'esi-clones.read_implants.v1', 'esi-clones.read_clones.v1'                                                                         | Fully Enabled with a Sec Group Filter |
| Fleet                     | `CT_CHAR_FLEET_MODULE` (`True`)         | nill                                                   | Character Fleet Tools                           | 'esi-fleets.read_fleet.v1', 'esi-fleets.write_fleet.v1`                                                                            | Future Version                        |
| Mail                      | `CT_CHAR_MAIL_MODULE` (`False`)         | `CT_CHAR_ACTIVE_IGNORE_MAIL_MODULE` (`False`)          | Character Mail Views                            | 'esi-mail.read_mail.v1`                                                                                                            | Fully Enabled                         |
| Helpers                   | `CT_CHAR_HELPER_MODULE` (`True`)        | `CT_CHAR_ACTIVE_IGNORE_HELPER_MODULE` (`False`)        | Character Helpers                               | 'esi-ui.open_window.v1','esi-ui.write_waypoint.v1'                                                                                 | Future Version                        |
| Opportunities             | `CT_CHAR_OPPORTUNITIES` (`False`)       | nill                                                   | Character Opportunities                         | 'esi-characters.read_opportunities.v1'                                                                                             | Future Version                        |
| Loyalty Points            | `CT_CHAR_LOYALTYPOINTS_MODULE` (`True`) | `CT_CHAR_ACTIVE_IGNORE_LOYALTYPOINTS_MODULE` (`True`)  | Character LP                                    | 'esi-characters.read_loyalty.v1'                                                                                                   | Fully Enabled                         |
| Location                  | `CT_CHAR_LOCATIONS_MODULE` (`True`)     | `CT_CHAR_ACTIVE_IGNORE_LOCATIONS_MODULE` (`False`)     | Character location and current ship             | 'esi-location.read_location.v1', 'esi-location.read_online.v1', 'esi-location.read_ship_type.v1', 'esi-characters.read_fatigue.v1' | Fully enabled                         |
| Access lists              | `CT_CHAR_ACL_MODULE` (`True`)           | nill                                                   | Characters access lists                         | 'esi-access.read_lists.v1'                                                                                                         | Future Version                        |

### Extra Scopes

If `Assets`, `Clones`, `Wallets` or `Minning` are enabled these extra scopes are requested:

- `esi-universe.read_structures.v1`
- `esi-search.search_structures.v1`

this is to be able to lookup location names.

### Other Settings

| Setting                      | Default                                              | Description                                                                                                                                                  |
| ---------------------------- | ---------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `CT_CHAR_MAX_INACTIVE_DAYS`  | 3                                                    | Days till data is considered Stale                                                                                                                           |
| `CORPTOOLS_DISCORD_BOT_COGS` | `["corptools.cogs.routes", "corptools.cogs.locate"]` | Discord bot cogs to enable/disable                                                                                                                           |
| `CORPTOOLS_GUEST_HR_STATES`  | `["Guest"]`                                          | Configurable list of states considered valid for `guest_hr` permission to see.                                                                               |
| `CT_PAGINATION_SIZE`         | 30000                                                | Max items per page of data in the UI                                                                                                                         |
| `CT_USERS_CAN_FORCE_REFRESH` | False                                                | Set to `True` to force cache invalidation on a regular user requesting updates from the UI. Superusers will always cache invalidate on requesting an update. |
| `CT_GROUP_MANAGEMENT_AUDIT_LINKS` | True                                           | Set to `False` in `local.py` to hide the Audit column on Group Management request and member tables.                                                         |

## Contributing

Make sure you have signed the [License Agreement](https://developers.eveonline.com/resource/license-agreement) by logging in at https://developers.eveonline.com before submitting any pull requests. All bug fixes or features must not include extra superfluous formatting changes.

## Jakaja Improvement

- Skill lists can belong to multiple reusable categories. Doctrine checks expose those categories to the web UI, and the skill list check page uses AND filtering so every selected category must be present. Uncategorized skill lists are available under the `Other` category.
- Skill list details show missing skills by default and offer a `Show Trained Skills` switch for the complete requirement list. Completed skill lists can also be opened to inspect their requirements.
- Smart groups can define jump clone implant set filters. Each requirement row accepts any selected implant for that slot, and every row must match within the same clone.
