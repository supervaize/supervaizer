# Local Docker Testing


> **Created:** 2025-10-07
> **Updated:** 2026-10-04

> `supervaizer deploy local` runs the image that `deploy up` ships, with the same container environment. For day-to-day development use `supervaizer start --local` (see [2025_08_CLI.md](2025_08_CLI.md)). Requires Docker Compose v2 (`docker compose`).

## Quick Start

### Basic Local Test

```bash
# Test with default settings
supervaizer deploy local --name my-agent

# Test with custom port and a generated API key
supervaizer deploy local --name my-agent --port 8080 --generate-api-key
```

## Command Options

The `supervaizer deploy local` command supports the following options:

| Option               | Description                       | Default                |
| -------------------- | --------------------------------- | ---------------------- |
| `--name`             | Service name                      | prompted               |
| `--env`              | Environment (dev/staging/prod)    | dev                    |
| `--port`             | Local port to expose              | 8000                   |
| `--generate-api-key` | Generate secure API key           | false                  |
| `--generate-rsa`     | Generate RSA private key          | false                  |
| `--timeout`          | Service startup timeout (seconds) | 300                    |
| `--verbose`          | Show detailed output              | false                  |
| `--docker-files-only` | Generate the files, do not run them | false                |
| `--controller-file`  | Controller file name              | supervaizer_control.py |

The command builds the image, starts it with Docker Compose, waits for `/.well-known/health`, and then checks `/.well-known/health` and `/docs`.

## Secret Management

- `SUPERVAIZER_API_KEY`: generated with `--generate-api-key`, else `test-api-key-local`
- `SUPERVAIZER_PRIVATE_KEY`: generated with `--generate-rsa`, else the server generates one at startup

## Environment Variables

The generated `docker-compose.yml` sets the container environment at runtime. Nothing goes into build arguments or image layers.

- `SUPERVAIZER_ENVIRONMENT`, `SUPERVAIZER_HOST=0.0.0.0`, `SUPERVAIZER_PORT` (from `--port`), `SUPERVAIZER_LOG_LEVEL` (host value, else `INFO`)
- The controller secrets above
- Host values, when set, of `SUPERVAIZE_API_KEY`, `SUPERVAIZE_WORKSPACE_ID`, `SUPERVAIZE_API_URL`, `SUPERVAIZER_PUBLIC_URL`, `SUPERVAIZER_SERVER_ID`, and every `SUPERVAIZER_WORKSPACE_AUTH_*` variable. A Studio-registered v2 controller needs the workspace authorization variables to start.

The values are copied when the file is generated: re-run the command after you change them. The file holds credentials, so it is written with mode `600`, and the port is published on `127.0.0.1` only.

## Generated Files

The local command creates the following files in `.deployment/`:

```
.deployment/
├── Dockerfile              # Docker image definition
├── .dockerignore          # Docker ignore rules
├── docker-compose.yml     # Local testing configuration
└── logs/                  # Deployment logs (if any)
```

## Troubleshooting

### Common Issues

#### Environment Variable Issues

```
❌ ValidationError: workspace_id, api_key, api_url are None
```

**Solution**: Check if environment variables are properly set:

1. **Debug environment variables**:

   ```bash
   docker compose -f .deployment/docker-compose.yml run --rm <service-name> python debug_env.py
   ```

2. **Set required environment variables**:

   ```bash
   export SUPERVAIZE_API_KEY="your-api-key"
   export SUPERVAIZE_WORKSPACE_ID="your-workspace-id"
   export SUPERVAIZE_API_URL="https://app.supervaize.com"
   export SUPERVAIZER_PUBLIC_URL="https://your-app.com"
   ```

3. **Regenerate deployment files**:

   ```bash
   supervaizer deploy local --name my-agent --docker-files-only
   ```

4. **Check generated docker-compose.yml**:
   ```bash
   cat .deployment/docker-compose.yml
   ```

#### Docker Not Available

```
❌ Error: Docker is not available or not running
```

**Solution**: Install Docker and ensure it's running:

```bash
# macOS with Homebrew
brew install docker

# Start Docker Desktop
open -a Docker
```

#### Port Already in Use

```
❌ Error: Port 8000 is already in use
```

**Solution**: Use a different port:

```bash
supervaizer deploy local --port 8080
```

#### Service Startup Timeout

```
❌ Error: Service failed to start within timeout
```

**Solution**:

1. Check service logs:
   ```bash
   docker compose -f .deployment/docker-compose.yml logs
   ```
2. Increase timeout:
   ```bash
   supervaizer deploy local --timeout 600
   ```

#### Missing supervaizer_control.py

```
❌ Error: supervaizer_control.py not found
```

**Solution**: Ensure you're running from a Supervaizer project directory with a valid control file.

### Debug Mode

Use `--verbose` flag for detailed output:

```bash
supervaizer deploy local --verbose
```

This will show:

- Docker build logs
- Docker Compose output
- Detailed error messages

## Cleanup

### Stop Services

```bash
docker compose -f .deployment/docker-compose.yml down
```

### Remove Images

```bash
docker rmi my-agent-dev:local-test
```

### Clean Everything

```bash
docker compose -f .deployment/docker-compose.yml down --volumes --rmi all
```

To remove the generated files, run `supervaizer deploy clean`.

## Integration with CI/CD

The local testing can be integrated into CI/CD pipelines:

```yaml
# GitHub Actions example
- name: Test Local Deployment
  run: |
    supervaizer deploy local --generate-api-key --timeout 300
    docker compose -f .deployment/docker-compose.yml down
```
