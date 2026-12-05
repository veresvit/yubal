import { expect, test } from "@playwright/test";
import type { components } from "../../web/src/api/schema";

const videoUrl = "https://www.youtube.com/watch?v=abc123def45";
const playlistUrl = "https://www.youtube.com/playlist?list=PLabc123def45";

test("downloads submit per-job recording settings and show them on jobs", async ({
  page,
}) => {
  await page.route("**/api/jobs", (route) =>
    route.fulfill({ status: 201, json: { id: "queued-job" } })
  );
  await page.route("**/api/jobs/sse", (route) =>
    route.fulfill({
      contentType: "text/event-stream",
      body: `data: ${JSON.stringify({
        type: "snapshot",
        jobs: [
          {
            id: "existing-job",
            url: videoUrl,
            status: "pending",
            recording_selection: "source",
            album_edition: "Live",
          },
        ],
      })}\n\n`,
    })
  );

  await page.goto("./");
  const recordingSelection = page.getByRole("button", {
    name: /Recording selection/,
  });
  await expect(recordingSelection).toContainText(
    "Prefer official album recording"
  );
  await expect(page.getByText("Exact source · Live")).toBeVisible();
  await recordingSelection.click();
  await page
    .getByRole("option", { name: "Use exact source recording" })
    .click();
  await page.getByLabel("Album edition (optional)").fill("Clean");
  await page.getByLabel("Track, album, or playlist URL").fill(videoUrl);

  const [submitted] = await Promise.all([
    page.waitForRequest(
      (request) =>
        request.method() === "POST" && request.url().endsWith("/api/jobs")
    ),
    page.getByRole("button", { name: "Download", exact: true }).click(),
  ]);
  expect(submitted.postDataJSON()).toEqual({
    url: videoUrl,
    max_items: 100,
    recording_selection: "source",
    album_edition: "Clean",
  });
  await expect(recordingSelection).toContainText(
    "Prefer official album recording"
  );
  await expect(page.getByLabel("Album edition (optional)")).toBeEmpty();
});

test("subscriptions save recording settings and allow clearing an edition", async ({
  page,
}) => {
  type Subscription = components["schemas"]["SubscriptionResponse"];
  let subscription: Subscription | undefined;
  await page.route("**/api/subscriptions", async (route) => {
    if (route.request().method() === "POST") {
      const request: components["schemas"]["SubscriptionCreate"] = route
        .request()
        .postDataJSON();
      expect(request).toEqual({
        url: playlistUrl,
        max_items: 100,
        recording_selection: "source",
        album_edition: "Clean",
      });
      subscription = {
        id: "saved-playlist",
        type: "playlist",
        name: "Fixture playlist",
        enabled: true,
        created_at: "2026-01-01T00:00:00Z",
        last_synced_at: null,
        url: request.url,
        max_items: request.max_items ?? null,
        recording_selection: request.recording_selection ?? "canonical",
        album_edition: request.album_edition ?? null,
      };
      await route.fulfill({ status: 201, json: subscription });
    } else {
      await route.fulfill({
        json: { items: subscription ? [subscription] : [] },
      });
    }
  });
  await page.route("**/api/subscriptions/saved-playlist", async (route) => {
    const request: components["schemas"]["SubscriptionUpdate"] = route
      .request()
      .postDataJSON();
    expect(request).toEqual({
      recording_selection: "canonical",
      album_edition: null,
    });
    if (!subscription) throw new Error("Subscription was not created");
    subscription = {
      ...subscription,
      recording_selection:
        request.recording_selection ?? subscription.recording_selection,
      album_edition: request.album_edition ?? null,
    };
    await route.fulfill({ json: subscription });
  });

  await page.goto("./playlists");
  await page.getByRole("button", { name: /Recording selection/ }).click();
  await page
    .getByRole("option", { name: "Use exact source recording" })
    .click();
  await page.getByLabel("Album edition (optional)").fill("Clean");
  await page.getByLabel("Playlist URL to sync automatically").fill(playlistUrl);
  await page.getByRole("button", { name: "Subscribe", exact: true }).click();
  await expect(page.getByText("Exact source · Clean")).toBeVisible();

  await page.getByRole("button", { name: "Edit recording settings" }).click();
  const dialog = page.getByRole("dialog", { name: "Recording settings" });
  const selection = dialog.getByRole("button", { name: /Recording selection/ });
  const edition = dialog.getByLabel("Album edition (optional)");
  await expect(selection).toContainText("Use exact source recording");
  await expect(edition).toHaveValue("Clean");
  await selection.click();
  await page
    .getByRole("option", { name: "Prefer official album recording" })
    .click();
  await edition.clear();
  await dialog.getByRole("button", { name: "Save" }).click();

  await expect(dialog).toBeHidden();
  await expect(page.getByText("Official recording preferred")).toBeVisible();
});
