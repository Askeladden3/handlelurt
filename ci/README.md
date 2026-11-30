# CI job image

`ci/Dockerfile` builds the container that `.forgejo/workflows/weekly-extractor.yml`
runs in. It has Python + uv (plus the uv-managed Python from `.python-version`),
Node.js (JS actions run with `node` inside the job container), firefox-esr with
the Selenium libraries, git, zstd, curl and jq. Nothing is apt-installed per run.

It is stored in Forgejo's built-in container registry:

    git.lan.fuhr.no/ask/handlelurt-ci:<YYYYMMDD>

The package is public (it belongs to the public user `ask`), so the runner
pulls it without credentials.

## Build and publish a new version

Run this on any machine with Docker that reaches `git.lan.fuhr.no`, for
example docker-main:

```bash
TAG=$(date +%Y%m%d)
docker build -t git.lan.fuhr.no/ask/handlelurt-ci:$TAG -f ci/Dockerfile ci
# Log in with a Forgejo access token, not your password.
# Create one under Settings → Applications with scope "package: Read and write".
# Type this in your own terminal; the token is stored in ~/.docker/config.json.
docker login git.lan.fuhr.no -u ask
docker push git.lan.fuhr.no/ask/handlelurt-ci:$TAG
```

Then:

1. Set `container.image` in the workflow to the new tag, and commit both
   changes together.
2. Always use a **new** tag. The runner never re-pulls a tag it already has,
   so overwriting a tag would leave the runner on the old image.
3. Optionally, link the package to the repo: Forgejo → `ask` → Packages →
   `handlelurt-ci` → Settings → Link to repository.

Old tags are deleted by the cleanup rule under Settings → Packages (keep the
newest few).
