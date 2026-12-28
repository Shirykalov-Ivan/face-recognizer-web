import { test, expect } from "@playwright/test";

test("От импорта до опубликованной подборки", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Логин").fill("browser");
  await page.getByLabel("Пароль").fill(process.env.ACCOUNT_PASSWORD!);
  await page.getByRole("button", { name: "Войти" }).click();
  await page.getByRole("button", { name: "Создать архив" }).click();
  await page.getByLabel("Название").fill("Проверка");
  await page.getByRole("button", { name: "Создать", exact: true }).click();
  await page.getByText("Загрузить фото").click();
  await page.getByLabel("Название мероприятия").fill("Съёмка");
  await page.getByLabel("Дата мероприятия").fill("2026-01-03");
  await page.getByText("Создать мероприятие").click();
  await expect(page.getByLabel("Выберите мероприятие")).not.toHaveValue("0");
  const bytes = await page.evaluate(() => {
    const canvas = document.createElement("canvas");
    canvas.width = 500;
    canvas.height = 300;
    const ctx = canvas.getContext("2d")!;
    ctx.fillStyle = "navy";
    ctx.fillRect(0, 0, 500, 300);
    ctx.fillStyle = "yellow";
    ctx.fillRect(60, 40, 130, 130);
    return canvas.toDataURL().split(",")[1];
  });
  await page
    .locator("input[type=file]")
    .first()
    .setInputFiles({
      name: "sample.png",
      mimeType: "image/png",
      buffer: Buffer.from(bytes, "base64"),
    });
  await page.getByText("Загрузить (1)").click();
  await page
    .getByRole("button", { name: "Открыть", exact: true })
    .click({ timeout: 25000 });
  await page.getByRole("button", { name: "Закрыть" }).click();
  await page.reload();
  await page.getByText("Загрузить фото").click();
  await expect(page.getByLabel("Выберите мероприятие")).not.toHaveValue("0");
  await page.getByRole("button", { name: "Открыть", exact: true }).click();
  await page.getByText("Выделить лицо").click();
  await expect(page.locator(".canvas img")).toHaveJSProperty("complete", true);
  await expect
    .poll(() =>
      page
        .locator(".canvas img")
        .evaluate((el: HTMLImageElement) => el.naturalWidth),
    )
    .toBeGreaterThan(0);
  const box = (await page.locator(".canvas").boundingBox())!;
  await page.mouse.move(box.x + 70, box.y + 55);
  await page.mouse.down();
  await page.mouse.move(box.x + 200, box.y + 180);
  await page.mouse.up();
  await page.getByText("Создать сотрудника").click();
  await page.getByLabel("Фамилия и имя").fill("Тестовый сотрудник");
  await page.getByLabel("Код сотрудника").fill("T100");
  await page.getByText("Сохранить").click();
  await page.getByRole("button", { name: "Подписать", exact: true }).click();
  await expect(page.getByText("Снять подпись")).toBeVisible();
  await page.getByRole("button", { name: "Закрыть" }).click();
  await page.getByRole("button", { name: "Сотрудники" }).click();
  await page.getByText("Тестовый сотрудник").click();
  await expect(page.locator(".photos img")).toHaveCount(1);
  await page.setViewportSize({ width: 390, height: 850 });
  await page.locator(".photos img").click();
  await expect(page.locator(".rect")).toHaveCount(1);
  await expect(page.locator(".canvas img")).toBeVisible();
  await expect(page.getByText("Скачать оригинал")).toHaveCount(0);
  await page.getByRole("button", { name: "Закрыть" }).click();
  await page.getByRole("button", { name: "Хранилище" }).click();
  await expect(page.getByText("Доступно приложению")).toBeVisible();
  await expect(
    page.getByRole("progressbar", { name: "Занято на диске" }),
  ).toBeVisible();
});

test("Смена пароля и повторный вход", async ({ page }) => {
  test.skip(
    process.env.DISPOSABLE_ACCOUNT !== "1",
    "Только для временной учётной записи",
  );
  const password = process.env.ACCOUNT_PASSWORD!;
  const changed = "Qa-" + crypto.randomUUID();
  await page.setViewportSize({ width: 390, height: 850 });
  await page.goto("/");
  async function login(value: string) {
    await page.getByLabel("Логин").fill("qa-password");
    await page.getByLabel("Пароль").fill(value);
    await page.getByRole("button", { name: "Войти" }).click();
    await expect(page.getByText("Нет доступных архивов")).toBeVisible();
    await expect(
      page.getByRole("region", { name: "Диск фотоархива" }),
    ).toHaveCount(0);
  }
  await login(password);
  await page.getByRole("button", { name: "Сменить пароль" }).click();
  await page.getByLabel("Текущий пароль").fill(password);
  await page.getByLabel("Новый пароль", { exact: true }).fill(changed);
  const repeat = page.getByLabel("Повторите новый пароль");
  await repeat.fill(changed + "x");
  await page.getByRole("button", { name: "Сохранить пароль" }).click();
  await expect(page.getByRole("alert")).toHaveText("Новые пароли не совпадают");
  await repeat.fill(changed);
  await page.getByRole("button", { name: "Сохранить пароль" }).click();
  await expect(page.getByText(/Пароль изменён/)).toBeVisible();
  await page.getByRole("button", { name: "Готово" }).click();
  await page.getByRole("button", { name: "Выйти" }).click();
  await login(changed);
});
