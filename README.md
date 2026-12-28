# NAVCAN Upper Winds

Compare historical NAV CANADA upper-wind forecasts by station, altitude and UTC forecast start date. The dashboard reads the existing navcanada-scraper archive. It needs no persistent volume.

## Run

Set NAVCAN_MONGO_URI to a MongoDB connection string and NAVCAN_ICAO_CODES to a comma-separated station list. Each station must have its own database with an upper_winds collection. The app only queries the raw bulletin text and document ID.

For local development, use Python 3.13 and uv.

```sh
uv sync --frozen
uv run streamlit run app.py --server.address=127.0.0.1
uv run python -m unittest discover
```

For Luna, initialize the submodule and run from the stack root.

```sh
git submodule update --init navcan-winds
docker compose -f compose/docker-compose.yml up -d --build --no-deps navcan-winds
```

Docktail routes HTTPS to container port 8501. The health check tests Streamlit. Use the dashboard to check database connectivity. Refresh clears the shared five-minute station cache.

## Interpretation

Each station and exact validity window contributes one bulletin. The most recent issue wins, with ties resolved by document ID and entry order. Windows with different boundaries can overlap. The date range includes all starts on both selected UTC dates.

Statistics weight each window equally. Speed and temperature use population variance. Direction uses the circular mean and one minus the mean resultant length for circular variance. Calm winds have no direction. Missing readings are excluded from that metric and exported as blanks. The CSV includes all measurements for the selected forecasts.
