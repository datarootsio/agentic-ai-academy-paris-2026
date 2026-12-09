// Real demo directory/login integration, without modifying the seeded balances.
async page => {
  const check = (condition, message) => { if (!condition) throw new Error(message) }
  await page.goto('http://127.0.0.1:5275')
  await page.evaluate(() => sessionStorage.removeItem('saving-streak-starter-email'))
  await page.reload()
  await page.getByRole('heading', { name: 'Sign in', exact: true }).waitFor()
  await page.getByRole('button', { name: 'Continue as Anke Peeters', exact: true }).waitFor()
  check(await page.getByRole('button', { name: /^Continue as / }).count() === 3, 'Three demo choices must load')
  await page.getByRole('textbox', { name: 'Email address' }).fill('unknown@example.com')
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await page.getByRole('alert').filter({ hasText: 'Choose a demo profile' }).waitFor()
  check(await page.getByRole('navigation').count() === 0, 'Unknown email must not enter the dashboard')
  for (const [name, first, email] of [['Anke Peeters', 'Anke', 'anke@example.com'], ['Bram De Vos', 'Bram', 'bram@example.com'], ['Lina Janssens', 'Lina', 'lina@example.com']]) {
    await page.getByRole('button', { name: `Continue as ${name}`, exact: true }).click()
    await page.getByRole('heading', { name: `Hello, ${first}.`, exact: true }).waitFor()
    await page.waitForFunction(() => document.querySelector('.stats strong')?.textContent !== '—')
    if (first === 'Anke') {
      const latest = page.getByRole('region', { name: 'Latest loyalty bonus' })
      check((await latest.innerText()).includes('+12'), 'The latest payout is visible on Overview')
      await page.getByRole('heading', { name: 'Upcoming bonuses' }).waitFor()
      await latest.getByRole('button', { name: 'View bonus history' }).click()
      check(await page.getByRole('button', { name: 'Bonuses', exact: true }).getAttribute('aria-pressed') === 'true',
        'The shortcut opens filtered bonus history')
      const payouts = page.getByRole('row').filter({ has: page.getByRole('cell', { name: 'Loyalty bonus', exact: true }) })
      await payouts.first().waitFor()
      check(await payouts.count() === 1 && (await payouts.innerText()).includes('+12'), 'Anke has one €120 anniversary payout')
      await page.getByRole('cell', { name: 'Bonus forfeited', exact: true }).first().waitFor()
      check(await page.getByRole('cell', { name: 'Deposit', exact: true }).count() === 0, 'Bonus history excludes ordinary deposits')
      const originalViewport = page.viewportSize()
      await page.setViewportSize({ width: 320, height: 900 })
      check(await page.locator('.history .table-scroll').evaluate(el => el.scrollWidth <= el.clientWidth),
        'Mobile bonus history must show points without horizontal scrolling')
      if (originalViewport) await page.setViewportSize(originalViewport)
      await page.getByRole('button', { name: 'All activity' }).click()
      await page.getByRole('cell', { name: 'Deposit', exact: true }).first().waitFor()
      await page.getByRole('button', { name: 'Overview', exact: true }).click()
    }
    const before = await page.locator('.stats strong').allTextContents()
    check(await page.getByRole('textbox', { name: 'Customer', exact: true }).count() === 0, 'Raw customer IDs should not be shown')
    await page.reload()
    await page.getByRole('heading', { name: `Hello, ${first}.`, exact: true }).waitFor()
    await page.waitForFunction(() => document.querySelector('.stats strong')?.textContent !== '—')
    check(JSON.stringify(await page.locator('.stats strong').allTextContents()) === JSON.stringify(before), 'Session restore must preserve balances')
    await page.getByRole('button', { name: 'Sign out', exact: true }).click()
    await page.getByRole('heading', { name: 'Sign in', exact: true }).waitFor()
    check(await page.evaluate(() => sessionStorage.getItem('saving-streak-starter-email')) === null, 'Sign out must clear remembered email')
    await page.getByRole('textbox', { name: 'Email address' }).fill(` ${email.toUpperCase()} `)
    await page.getByRole('button', { name: 'Sign in', exact: true }).click()
    await page.getByRole('heading', { name: `Hello, ${first}.`, exact: true }).waitFor()
    await page.getByRole('button', { name: 'Sign out', exact: true }).click()
  }
  for (const width of [1280, 390, 320]) {
    await page.setViewportSize({ width, height: 900 })
    check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `Login overflows at ${width}px`)
    check(/for\s+good/.test(await page.getByRole('heading', { level: 1 }).innerText()), 'Login headline must preserve word spacing')
  }
  return { passed: true, checks: ['real demo directory', 'unknown email', 'three demo logins', 'email normalization', 'session restore', 'sign out', 'desktop/mobile login'] }
}
