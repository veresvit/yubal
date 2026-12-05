# Yubal HomeServer on TrueNAS SCALE

## Recording selection

Choose **Prefer official album recording** for the existing behavior. Yubal prefers the official album audio, then the official music video, then the submitted recording. Choose **Use exact source recording** to download the video linked by the submission or each playlist entry. Yubal can still use album metadata to organize those downloads. If a source recording is unavailable, the job reports it.

Enter an **Album edition** such as `Clean` or `Live` to append it to the album folder and embedded album title. Exact-source jobs with a blank edition use `Source` and write under `_Source/` in the library. Automatic lyrics matching is disabled for these downloads and for explicit edition labels. Where album metadata is unavailable, an edition still gets its own output location. Playlist files are separate for each recording mode and edition.

New audio carries the original and downloaded video IDs. When the destination contains a different recording, Yubal uses a video-ID suffix or reports a collision if that path is also occupied. Exact-source jobs apply the same collision protection to older files with unknown provenance. Choose a different label if the edition folder already belongs to an album with that literal title. Existing clients and subscriptions default to the official recording preference. Saved subscription options apply to manual and scheduled syncs.

The CLI accepts the same options through `yubal download URL DESTINATION --recording-selection source --album-edition Clean`.

## Release checks

From the tested `homeserver` branch, build the Linux amd64 release candidate with `docker build --platform linux/amd64 -t yubal:homeserver-check .`. The image builds the Python workspace with the locked yt-dlp default extras and includes bundled EJS, Deno, FFmpeg, and ffprobe. Solver updates arrive through updated dependency locks and image builds. YouTube account and format restrictions can still affect extraction.

Test a known accessible video for metadata and an audio format inside that image. Set `TEST_VIDEO_URL` to the video URL and `COOKIES_FILE` to an absolute path for a private copy of a valid Netscape cookie export.

```sh
docker run --rm yubal:homeserver-check python -m yt_dlp \
  --ignore-config --no-remote-components --simulate -f bestaudio \
  --print '%(id)s %(format_id)s %(acodec)s %(duration)s' "$TEST_VIDEO_URL"

docker run --rm --entrypoint /bin/sh \
  --mount "type=bind,src=$COOKIES_FILE,dst=/run/cookies.txt,readonly" \
  yubal:homeserver-check -ec '
    cp /run/cookies.txt /tmp/cookies.txt
    exec python -m yt_dlp --ignore-config --no-remote-components --simulate \
      --cookies /tmp/cookies.txt -f bestaudio \
      --print "%(id)s %(format_id)s %(acodec)s %(duration)s" "$1"
  ' sh "$TEST_VIDEO_URL"
```

Use the authenticated check only on a trusted local machine. The temporary cookie copy is removed with the container. Keep cookie exports outside the checkout and CI.

After local acceptance, push the tested branch, check CI, and tag that commit `v0.10.0-hs.1`. The release workflow checks that the tag is on `homeserver`, reruns CI, validates the exact metadata-action tag, and smoke-tests the final amd64 image before publishing amd64 and arm64 manifests.

```sh
git push origin homeserver
git tag -a v0.10.0-hs.1 -m 'Yubal HomeServer 0.10.0-hs.1'
git push origin refs/tags/v0.10.0-hs.1
```

Check the package visibility in GHCR after the first publish. If the package is private, configure TrueNAS with a credential that can pull it, or make the package public. Verify that a client with the same registry access as TrueNAS can pull `ghcr.io/veresvit/yubal:0.10.0-hs.1` for `linux/amd64`.

The root `uv` Dependabot entry targets `homeserver`. GitHub reads Dependabot settings from the default branch. Install that configuration change on the default branch if it remains `master`. Dependency PRs go through CI and publication still requires a release tag.

## Migration

1. Stop the production **yubal** app in **Apps → Installed**. Save its existing Custom App YAML and snapshot or back up the storage mounted at `/app/config`. Record the snapshot or backup used for rollback. Keep the existing library mounted at `/app/data` for the production app.
2. From the backup, make two configuration copies. Start a test Custom App with one copy and an isolated music destination. Give it a distinct container name and port and set `YUBAL_SCHEDULER_ENABLED=false` for the rehearsal.
3. Check startup, ownership, cookies, and subscription migration. Existing subscriptions should show canonical mode and a blank edition. Exercise a subscription edit and manual sync. On an isolated library, run the [manual Clean playlist fixture](https://www.youtube.com/playlist?list=PL82iAjhG1bt1bRpGNLK31Pf-BDRTjZg6h) in exact-source mode with the `Clean` edition. Compare downloaded IDs with playlist IDs, check the album tags and M3U paths, and submit the same job again to verify deduplication.
4. Rehearse rollback on the test app. Stop it, restore the original image, mount the second pre-migration configuration copy, and verify that the upstream app starts and lists subscriptions. Stop the test app before proceeding.
5. In the production Custom App YAML, replace only the image reference. Keep the existing environment, mounts, permissions, cookies, and network settings.

   ```diff
   -image: ghcr.io/guillevc/yubal:0.10.0
   +image: ghcr.io/veresvit/yubal:0.10.0-hs.1
   ```

6. Save the Custom App, start it if necessary, and verify that the WebUI opens, the subscription list loads, and the expected library is mounted.

See the TrueNAS guides for [Custom App YAML](https://apps.truenas.com/managing-apps/installing-custom-apps/) and [dataset snapshots](https://www.truenas.com/docs/scale/datasets/snapshots/managesnapshots/).

## Rollback

1. Stop **yubal** and restore `image: ghcr.io/guillevc/yubal:0.10.0` in the Custom App YAML.
2. Restore the pre-migration `/app/config` backup, including the SQLite database and its directory. The old image can fail to start against the converted database. When the configuration and music share a dataset, restore only the configuration directory from the snapshot or backup, for example by copying from a snapshot clone. Preserve files written to the music library since the upgrade.
3. Start the upstream app and verify startup, subscriptions, cookies, and the library mount.
