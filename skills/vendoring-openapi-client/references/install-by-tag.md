# Install a client its producer publishes

When the producer publishes its own client by git tag, install that. Don't vendor:
no snapshot, sidecar, generated tree, carve-outs or drift guard. Vendoring would give
you a second copy to keep fresh, of code the producer already tests against its app.

**To find out,** look for `clients/python/pyproject.toml` in the producer's repo, and for
its tags: `git ls-remote --tags <producer url>`. The prefix is `v` or `sdk-v`.

```toml
[project]
dependencies = ["<CLIENT_DISTRIBUTION>"]

[tool.uv.sources]
<CLIENT_DISTRIBUTION> = { git = "https://github.com/<owner>/<repo>.git", subdirectory = "clients/python", tag = "v1.2.3" }
```

- **`uv.lock` is the provenance record.** It holds the tag and the commit it resolved to,
  so a sidecar would only repeat it. Commit it, and install with `--locked`.
- **The tag is the pin.** uv enforces no version floor against a git source, so a
  `>=1.2` beside it documents intent and nothing more.
- **Nothing moves it for you.** Dependabot doesn't bump `tool.uv.sources` git tags. To
  upgrade, change the tag, run `uv sync`, and read the producer's changelog.
- **Use the https URL.** An SSH host alias works on one machine and breaks CI. A private
  producer needs a credential in CI, for the install and nothing else.
- **Which tag matches production:** where client and app share a version, `info.version`
  in the running service's `/openapi.json`. Otherwise, the producer's changelog says.

**Vendor instead** when you need only part of a large surface and the producer won't publish
that part, or when it publishes no tag you can install.
