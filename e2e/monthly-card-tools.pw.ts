import { expect, test } from './fixtures'

const backend = `http://127.0.0.1:${process.env.AUTO_MAS_E2E_BACKEND_PORT ?? 36174}`

type RegistryRecord = {
  uid: string
  info: { plugin_name: string; source: string; enabled: boolean; state: string }
}

test.describe('@monthly-card monthly card reminder tools panel', () => {
  test.skip(
    process.env.AUTO_MAS_E2E_IN_PLACE === '1' || process.env.AUTO_MAS_E2E_REAL === '1',
    'Isolated browser profile only'
  )

  test('manages games and cards from the tools tab', async ({ app, page }) => {
    const post = async <T = unknown>(endpoint: string, data: object): Promise<T> => {
      const response = await page.request.post(`${backend}${endpoint}`, { data })
      await expect(response).toBeOK()
      const body: T & { code: number; message: string } = await response.json()
      expect(body.code, `${endpoint}: ${body.message}`).toBe(200)
      return body
    }
    const getRecord = async () => {
      const { data } = await post<{ data: Record<string, RegistryRecord> }>(
        '/api/plugin_registry/get',
        {}
      )
      return Object.values(data).find(
        record => record.info.plugin_name === 'monthly_card_reminder'
      )
    }
    await expect.poll(getRecord).toMatchObject({
      info: { source: 'local', enabled: false, state: 'disabled' },
    })
    const record = (await getRecord())!
    const command = async (field: 'enable' | 'disable') => {
      const { data: taskId } = await post<{ data: string }>('/api/config/triggers/write', {
        configUid: record.uid,
        group: 'info',
        field,
        value: true,
      })
      await expect
        .poll(
          async () => {
            const { data } = await post<{ data: { state: string } }>(
              '/api/config/triggers/result',
              { taskId }
            )
            return data
          },
          { message: `monthly_card_reminder ${field} trigger`, timeout: 30_000 }
        )
        .toMatchObject({ state: 'succeeded' })
    }

    const panel = page.locator(
      '.mas-plugin-root[data-plugin-id="monthly_card_reminder"][data-plugin-page="overview"]'
    )
    const modalFooterOk = () => page.locator('.ant-modal-footer .ant-btn-primary').last()
    const confirmOk = () => page.getByRole('tooltip').getByRole('button', { name: 'OK' })

    try {
      await command('enable')
      await expect.poll(getRecord).toMatchObject({
        info: { enabled: true, state: 'enabled' },
      })

      await app.goto('/tools')
      await page.getByRole('tab', { name: 'Monthly Card Reminder' }).click()
      await expect(panel).toBeVisible()
      await expect(panel.getByText('Reminder settings', { exact: true })).toBeVisible()
      await expect(panel.getByText('Games & monthly cards', { exact: true })).toBeVisible()
      await expect(panel.getByText('No games registered yet; add one to get started')).toBeVisible()
      // 0 裸 i18n key
      await expect(panel.locator('text=/plugins\\.monthly_card_reminder\\./')).toHaveCount(0)

      await panel.getByRole('button', { name: 'Add game' }).click()
      await page.getByPlaceholder('Game name').fill('Arknights')
      await modalFooterOk().click()
      await expect(panel.getByText('Arknights', { exact: true })).toBeVisible()

      await panel.getByRole('button', { name: 'Add account', exact: true }).click()
      await page.getByPlaceholder('User', { exact: true }).fill('Douya')
      await page.getByRole('spinbutton', { name: 'Days left' }).fill('3')
      await page.getByPlaceholder('Note', { exact: true }).fill('Main account')
      await modalFooterOk().click()
      await expect(panel.getByText('Expiring soon', { exact: true })).toBeVisible()
      await expect(panel.getByText('Main account', { exact: true })).toBeVisible()
      await app.evidence('monthly-card-added')

      await panel.getByRole('button', { name: 'Add game' }).click()
      await page.getByPlaceholder('Game name').fill('Second game')
      await modalFooterOk().click()
      const headers = panel.getByRole('columnheader', { name: 'Remaining', exact: true })
      await expect(headers).toHaveCount(2)
      const [first, second] = await Promise.all([headers.nth(0).boundingBox(), headers.nth(1).boundingBox()])
      expect(Math.abs(first!.x - second!.x)).toBeLessThan(1)
      await panel.getByRole('button', { name: 'Delete game' }).last().click()
      await confirmOk().click()
      await expect(headers).toHaveCount(1)

      const testResponse = page.waitForResponse(response => response.url().endsWith('/test-notification'))
      await panel.getByRole('button', { name: 'Send test notification' }).click()
      expect((await (await testResponse).json()).code).toBe(400)

      // 隔离环境未启用任何通知渠道：立即检查应报告发送失败。
      await panel.getByRole('button', { name: 'Check now' }).click()
      await expect(
        page.getByText("Couldn't send. Check your notification channels and try again.")
      ).toBeVisible()

      await panel.getByRole('button', { name: 'Edit', exact: true }).click()
      await page.getByRole('spinbutton', { name: 'Days left' }).fill('30')
      await modalFooterOk().click()
      await expect(panel.getByText('Active', { exact: true })).toBeVisible()
      await expect(panel.getByText('30', { exact: true }).first()).toBeVisible()

      // 重载后数据仍在（真实落盘）。
      await page.reload()
      await page.getByRole('tab', { name: 'Monthly Card Reminder' }).click()
      await expect(panel.getByText('Active', { exact: true })).toBeVisible()
      await expect(panel.getByText('Douya', { exact: true })).toBeVisible()
      await app.evidence('monthly-card-reloaded')

      await panel.getByRole('button', { name: 'Delete', exact: true }).click()
      await expect(confirmOk()).toBeVisible()
      await confirmOk().click()
      await expect(panel.getByText('Douya', { exact: true })).toHaveCount(0)

      await panel.getByRole('button', { name: 'Delete game' }).click()
      await expect(confirmOk()).toBeVisible()
      await confirmOk().click()
      await expect(panel.getByText('No games registered yet; add one to get started')).toBeVisible()
    } finally {
      if ((await getRecord())?.info.enabled) await command('disable')
    }
  })
})