# Text to Image Generator

## Modal token persistence in Docker

The container is configured with `MODAL_CONFIG_PATH=/home/.modal.toml` so auth is stored in the bind-mounted workspace and survives `docker compose down` / `up`.

Inside the container, run:

```bash
modal token new
```

Then verify:

```bash
cat /home/.modal.toml
```