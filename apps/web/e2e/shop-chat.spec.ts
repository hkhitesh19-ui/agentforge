import { expect, test } from "@playwright/test";

const API_BASE = process.env.E2E_API_BASE_URL ?? "http://127.0.0.1:8000";

test("runs the shop order assistant from the chat page", async ({ page, request }) => {
  const imported = await request.post(
    `${API_BASE}/api/v1/templates/shop-order-assistant/import`,
    { data: {} },
  );
  expect(imported.status()).toBe(201);
  const { id } = (await imported.json()) as { id: string };

  try {
    const published = await request.post(`${API_BASE}/api/v1/workflows/${id}/publish`);
    expect(published.ok()).toBeTruthy();

    await page.goto(`/chat?workflow=${id}`);
    await page.getByRole("textbox").fill("Where is order 1001?");
    await page.getByRole("button", { name: "Send" }).click();

    await expect(page.getByText("succeeded").first()).toBeVisible({ timeout: 20_000 });
    await expect(page.getByText("orders.lookup").first()).toBeVisible();
    await expect(page.getByText("mock response").first()).toBeVisible();

    await page.getByRole("textbox").fill("Where is order 9999?");
    await page.getByRole("button", { name: "Send" }).click();

    await expect(page.getByText("support.create_handoff").first()).toBeVisible({
      timeout: 20_000,
    });
    await expect(page.getByText("succeeded").first()).toBeVisible();
  } finally {
    await request.delete(`${API_BASE}/api/v1/workflows/${id}`);
  }
});
