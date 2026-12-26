# Installing In Frame on a private NAS

Use an administrator-managed Linux Docker host with UGOS accounts, systemd, nginx auth_request, HTTPS and the [House Apps prerequisites](house_apps/README.md). This path uses a private Unix socket with no published container port. By default the phone authenticates to the host and the app checks a single trusted member header. Local loopback mode is for development only.

### Optional login-free household access

Set `"open_lan": true` in the private installation file to allow browsing, playback details, dialogue and cast review to everyone on the configured networks. Every device on those networks can view shared sessions and save approvals. Exclude untrusted clients and guest Wi-Fi. The proxy applies the same LAN and host checks, strips client identity and supplies a dedicated non-administrator identity. The installer must configure both the proxy and app together. Account recovery and signed update administration still require authentication. Administrators use `/login` and `/admin/updates` directly in this mode. Leave the setting off for individual sign-in.

## Bootstrap

1. Review [the example](house_apps/example.json) and make a private installation file outside Git. Choose unused numeric service IDs, an account allowlist, at least one administrator, an unused data path, an independent public signing key and the verified NAS certificate fingerprint. Supply the private dependency directory described in the House Apps guide. Keep the slug `in-frame` for upstream releases.
2. Set the HTTPS origin and a private LAN. For more than one subnet, set `additional_lans` to a list of RFC 1918 CIDRs. For an existing TLS proxy, replace `ip`, `key` and `cert` with `"reverse_proxy":{"listen_ip":"172.20.0.1","listen_port":8764,"trusted_ip":"172.20.0.2"}` using your private bridge addresses. Preserve Host, overwrite X-Forwarded-For at the edge, and permit only the configured peer. Do not publish this listener to the internet.
3. Follow the [first-install procedure](house_apps/README.md). The installer creates fresh paths and host units. Before bootstrapping, place an owner-readable `observer.json` in the configured local directory beside `app.json`. Use the [observer format](../README.md), with a Jellyfin URL reachable from the container. Give only the app UID access to the observer file. Copy approved [runtime data](../DATA.md) under `data/` there. Check the app UID can read the entire tree. The container mounts it read-only. No media share or Docker socket is required.
4. Validate nginx and the units. Verify the dedicated release public key independently, then bootstrap a signed version. For an offline bootstrap the administrator can stage the same two signed release files under `/etc/in-frame/update/seed/TAG/`. Verify the private health probe, configured sign-in behavior, rejection of off-LAN clients, film search and screen selection before enabling automatic checks. Keep the old deployment available until the new one passes. Test wired and Wi-Fi clients.
5. In Settings, members can manage their account and sign out. Administrators can open **Updates**. Use Manual until you have tested an update and rollback. The host authenticates administrators independently of the app.

## Shipping an update

The update channel consumes signed releases. Pushing a branch alone cannot deploy code. Run tests and build from a clean, reviewed commit. Keep a dedicated Ed25519 private key on the release machine. Publish only the signed app bundle, its detached signature and reviewed release notes. For example, from the repository root on a release machine:

```sh
python -m unittest discover
docker build -f deploy/Dockerfile -t in-frame-test .
python deploy/house_apps/package_release.py v0.1.0-preview.1 --app in-frame --key ~/.ssh/in-frame-release
gh release create v0.1.0-preview.1 dist/v0.1.0-preview.1/app.json dist/v0.1.0-preview.1/app.json.sig --target "$(git rev-parse HEAD)" --prerelease --notes-file RELEASE.md
```

The companion polls GitHub, verifies the app-specific signature and exact file list, builds with its host-owned Dockerfile, runs an isolated preflight, waits for idle and checks the candidate's socket. On a failed health check it restores the previous image when one exists. Explicit rollback switches to Manual. A fresh install has no previous image.

The login broker, proxy, trusted key, host templates, dependencies, compose settings and data imports stay outside the signed code update. Review those separately. Back up the data and host configuration before migrations. Rolling back the image cannot reverse a migration. A move to a different release key requires an administrator to verify and install the replacement independently.

## Review storage

Match the deployment templates to the release. The cast review version adds `reviews.py` and `scenes.py` to the trusted bundle list and an app-owned, mode 0700 `decisions/` directory beside `data/`. Upgrading from preview.1 needs administrator review of the allowlist and Compose changes and creation of that directory before starting the new image. Keep the preview.1 templates with its bundle for recovery. A signed app update alone cannot make these host changes.

The app mounts `data/` read-only and writes only review state to `/decisions`. Back up this directory separately. Stage the [live timelines, private feed and referenced images](../DATA.md#live-timelines) and verify review access under the configured policy. In individual sign-in mode an ordinary member cannot read review samples or submit a choice. The queue is hidden if no feed exists. Pick one authoritative decision store before importing results from another machine.
