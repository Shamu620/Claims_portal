// Signs Lighthouse in before it audits the authenticated pages.
module.exports = async (browser, context) => {
  const page = await browser.newPage();
  await page.goto("http://localhost:8000/login/");
  await page.type("input[name=user_input]", process.env.E2E_USER || "e2e-admin");
  await page.type("input[name=password]", process.env.E2E_PASSWORD || "E2e-Passw0rd!x");
  await Promise.all([page.waitForNavigation(), page.click("button[type=submit]")]);
  await page.close();
};
