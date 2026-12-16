set shell := ["bash", "-euo", "pipefail", "-c"]

# List available recipes
default:
    @just --list

# Run Python unit and E2E tests
test:
    pytest -v

# Run Bats shell script tests and ShellCheck linting
lint:
    shellcheck scripts/*.sh sandbox/*.sh
    bats tests/test_scripts.bats

# Run all unit, lint, and script tests
check: test lint

# Build the Arch Linux sandbox Docker image
sandbox-build:
    docker build -t homelander-arch-sandbox:latest -f sandbox/Dockerfile sandbox

# Run fast automated E2E tests inside a fresh Arch Linux Docker container
sandbox-test:
    ./sandbox/run-sandbox-tests.sh --mode fast

# Run full Nix + Home Manager E2E test inside Arch Linux Docker container (downloads Nix)
sandbox-full:
    ./sandbox/run-sandbox-tests.sh --mode full-nix

# Open an interactive Fish shell inside the Arch Linux sandbox
sandbox-shell:
    docker compose -f sandbox/docker-compose.yml run --rm arch-sandbox
