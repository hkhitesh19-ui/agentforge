import { expect, test } from "@playwright/test";

const API_BASE = process.env.E2E_API_BASE_URL ?? "http://127.0.0.1:8000";
const TEMPLATE_NAME = "Shop order assistant";

async function workflowIdsNamed(request: import("@playwright/test").APIRequestContext) {
  const response = await request.get(`${API_BASE}/api/v1/workflows`);
  expect(response.ok()).toBeTruthy();
  const body = (await response.json()) as { id: string; name: string }[];
  return body.filter((item) => item.name === TEMPLATE_NAME).map((item) => item.id);
}

test("imports a template and shows it as a draft", async ({ page, request }) => {
  const before = new Set(await workflowIdsNamed(request));

  await page.goto("/templates");
  const card = page.getByTestId("template-shop-order-assistant");
  await expect(card).toBeVisible();
  await expect(card).toContainText("runnable");
  await expect(card).toContainText("order service");

  await card.getByRole("button", { name: "Create draft" }).click();
  await expect(page.getByText(`Draft created: ${TEMPLATE_NAME}`)).toBeVisible();

  await page.getByRole("link", { name: "Open workflows to publish and run it" }).click();
  await expect(page.getByRole("heading", { name: "Workflows", exact: true })).toBeVisible();
  await expect(page.getByText(TEMPLATE_NAME).first()).toBeVisible();

  for (const id of await workflowIdsNamed(request)) {
    if (!before.has(id)) {
      await request.delete(`${API_BASE}/api/v1/workflows/${id}`);
    }
  }
});
