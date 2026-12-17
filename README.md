# Google Places for Home Assistant

Names a coordinate by the nearest place
[Google Places API (New)](https://developers.google.com/maps/documentation/places/web-service/nearby-search) knows
about, such as a shop, a vet or a park. It exists for the
[Location Timeline Card](https://github.com/gaborbernat/timeline_card) fork, which asks it to name stops outside your
zones; any frontend card or script that speaks Home Assistant's websocket API can use it the same way.

## Install

1. In Marketplace, add `https://github.com/gaborbernat/ha-google-places` as a custom repository of type _Integration_,
   install **Google Places**, and restart Home Assistant.
1. Create a key in [Google Cloud](https://console.cloud.google.com/): pick or create a project, link a billing account,
   enable **Places API (New)**, then create an API key under _APIs & Services > Credentials_. Restricting the key to
   Places API (New) limits what a leaked key can do.
1. Add the **Google Places** integration in _Settings > Devices & services_ and paste the key. Setup makes one test
   search near your home and tells you whether Google rejected the key or could not be reached.

## Use

Send `google_places/nearby` with `latitude` and `longitude` from an admin account; other users get `unauthorized`, so
they cannot spend the key's budget:

```json
{
  "id": 7,
  "type": "google_places/nearby",
  "latitude": 34.15981,
  "longitude": -118.59313
}
```

The result is the nearest place, or `null` when nothing is close:

```json
{
  "name": "Serrania Park",
  "kind": "Park",
  "address": "20864 Wells Dr, Woodland Hills"
}
```

A lookup first searches 50 m around the point for any place. When that finds nothing it searches 150 m for parks,
trails, beaches and playgrounds, because a stop on a trail is often away from the single point Google keeps for the
whole park. The wider search stays small so a house next to a park is not named after it. Names come back in Home
Assistant's language.

## Cost

Each search is one Nearby Search Pro request. Google gives 5,000 of those free each month and bills the rest, so check
the [current pricing](https://developers.google.com/maps/billing-and-pricing/pricing) before relying on it. Results,
including empty ones, are kept in Home Assistant storage for 30 days per spot of about 11 m, and lookups for the same
spot that arrive together share one request, so a place you stop at often costs one or two requests a month. A request
asks only for the name, type and short address, which keeps it in the Pro tier and gives up after 15 seconds.

The **Requests this month** sensor (`sensor.google_places_requests_this_month`) counts every request sent to Google
since the start of the month in Home Assistant's time zone, failed ones included, and drops to 0 when a new month
starts. Cached answers are not counted. The count survives restarts. To get a warning before the free tier runs out,
trigger an automation when the sensor goes above a number such as 4,000.
