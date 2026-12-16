globalThis.__AUTO_MAS_PLUGIN_MODULE__ = (function () {
  const { vue, antd, ui, icons } = globalThis.__AUTO_MAS_HOST__
  const { computed, defineComponent, h, onMounted, ref } = vue

  const STATUS_TONE = { normal: 'neutral', reminding: 'warning', expired: 'error' }
  const UTC8_OFFSET_MS = 8 * 60 * 60 * 1000
  const DAY_MS = 24 * 60 * 60 * 1000

  function todayUtc8Iso() {
    return new Date(Date.now() + UTC8_OFFSET_MS).toISOString().slice(0, 10)
  }

  function addDaysIso(baseIso, days) {
    const [year, month, day] = baseIso.split('-').map(Number)
    const shifted = new Date(Date.UTC(year, month - 1, day) + days * DAY_MS)
    if (Number.isNaN(shifted.getTime()) || shifted.getUTCFullYear() > 9999) return ''
    return shifted.toISOString().slice(0, 10)
  }

  return defineComponent({
    name: 'MonthlyCardOverview',
    props: {
      panel: { type: Object, required: true },
    },
    setup(props) {
      const panel = props.panel
      const t = (key, params) => panel.t(key, params)

      const loading = ref(true)
      const loadError = ref('')
      const state = ref(null)
      const busy = ref(false)
      const checking = ref(false)
      const testing = ref(false)
      const gameModal = ref({ open: false, mode: 'add', uid: '', name: '' })
      const cardModal = ref({
        open: false,
        mode: 'add',
        gameUid: '',
        uid: '',
        user: '',
        days: 30,
        originalDays: 30,
        originalExpireDate: '',
        note: '',
      })

      async function load() {
        loading.value = true
        loadError.value = ''
        try {
          const result = await panel.request('GET', '/state')
          if (!result.ok || result.data?.code !== 200) {
            throw new Error(result.data?.message || t('loadFailed'))
          }
          state.value = result.data.data
        } catch (error) {
          loadError.value = String(error?.message || error || t('loadFailed'))
        } finally {
          loading.value = false
        }
      }

      async function post(path, body) {
        const result = await panel.request('POST', path, body)
        if (!result.ok || result.data?.code !== 200) {
          throw new Error(result.data?.message || t('loadFailed'))
        }
        return result.data
      }

      // 写操作统一入口：成功后回读后端状态，失败保留弹窗输入并提示。
      async function run(path, body, okKey) {
        busy.value = true
        try {
          await post(path, body)
          panel.notify('success', t(okKey))
          await load()
          return true
        } catch (error) {
          panel.notify('error', String(error?.message || error))
          return false
        } finally {
          busy.value = false
        }
      }

      const toggleEnabled = checked => void run('/settings', { enabled: checked }, 'saved')
      const changeTime = value => {
        const clock = typeof value === 'string' ? value : value?.format?.('HH:mm')
        if (clock) void run('/settings', { notifyTime: clock }, 'saved')
      }

      async function sendTestNotification() {
        testing.value = true
        try {
          await post('/test-notification')
          panel.notify('success', t('check.testSent'))
        } catch (error) {
          panel.notify('error', String(error?.message || error))
        } finally {
          testing.value = false
        }
      }

      async function checkNow() {
        checking.value = true
        try {
          const data = (await post('/check-now')).data
          const severity =
            data.result === 'sent'
              ? 'success'
              : data.result === 'failed'
                ? 'error'
                : data.result === 'disabled'
                  ? 'warning'
                  : 'info'
          panel.notify(severity, t(`check.${data.result}`, { count: data.dueCount }))
          await load()
        } catch (error) {
          panel.notify('error', String(error?.message || error))
        } finally {
          checking.value = false
        }
      }

      const openAddGame = () => {
        gameModal.value = { open: true, mode: 'add', uid: '', name: '' }
      }
      const openRenameGame = game => {
        gameModal.value = { open: true, mode: 'rename', uid: game.uid, name: game.name }
      }
      async function submitGame() {
        const modal = gameModal.value
        const name = modal.name.trim()
        if (!name) return
        const ok =
          modal.mode === 'add'
            ? await run('/game/add', { name }, 'saved')
            : await run('/game/rename', { uid: modal.uid, name }, 'saved')
        if (ok) gameModal.value.open = false
      }
      // 工具页面板是只读外壳，panel.confirm 不可用；删除确认用宿主 ConfirmActionButton。
      const removeGame = game => run('/game/remove', { uid: game.uid }, 'saved')

      const openAddCard = game => {
        cardModal.value = {
          open: true,
          mode: 'add',
          gameUid: game.uid,
          uid: '',
          user: '',
          days: 30,
          originalDays: 30,
          originalExpireDate: '',
          note: '',
        }
      }
      const openEditCard = (game, card) => {
        cardModal.value = {
          open: true,
          mode: 'edit',
          gameUid: game.uid,
          uid: card.uid,
          user: card.user,
          days: card.days,
          originalDays: card.days,
          originalExpireDate: card.expireDate || '',
          note: card.note,
        }
      }
      const previewExpireDate = computed(() => {
        const modal = cardModal.value
        const days = modal.days
        if (typeof days !== 'number' || !Number.isInteger(days) || days < 0) return ''
        if (modal.mode === 'edit' && days === modal.originalDays && modal.originalExpireDate) {
          return modal.originalExpireDate
        }
        return addDaysIso(todayUtc8Iso(), days)
      })
      async function submitCard() {
        const modal = cardModal.value
        const user = modal.user.trim()
        if (!user || modal.days == null) return
        let ok
        if (modal.mode === 'add') {
          ok = await run(
            '/card/add',
            { gameUid: modal.gameUid, user, days: modal.days, note: modal.note },
            'saved'
          )
        } else {
          // 只有天数变化才携带 days，避免只改备注时重置计时基准。
          const body = { uid: modal.uid, user, note: modal.note }
          if (modal.days !== modal.originalDays) body.days = modal.days
          ok = await run('/card/update', body, 'saved')
        }
        if (ok) cardModal.value.open = false
      }
      const extendCardDays = (record, delta) => {
        const nextDays = Math.min(365000, Math.max(0, Number(record.remaining) || 0) + delta)
        return run('/card/update', { uid: record.uid, days: nextDays }, 'saved')
      }
      const removeCard = card => run('/card/remove', { uid: card.uid }, 'saved')

      const columnsFor = game =>
        computed(() => [
          // 各游戏表格共用列宽，备注列填充剩余空间。
          { title: t('card.user'), dataIndex: 'user', key: 'user', width: '20%', ellipsis: true },
          {
            title: t('card.remaining'),
            key: 'remaining',
            width: 90,
            customRender: ({ record }) => Math.max(0, record.remaining),
          },
          { title: t('card.expire'), dataIndex: 'expireDate', key: 'expire', width: 120 },
          {
            title: t('card.note'),
            dataIndex: 'note',
            key: 'note',
            customRender: ({ record }) =>
              h('span', { class: 'mcr-card-note' }, record.note || '—'),
          },
          {
            title: t('card.status'),
            key: 'status',
            width: 110,
            customRender: ({ record }) =>
              h(
                ui.StatusChip,
                { tone: STATUS_TONE[record.status] || 'neutral' },
                { default: () => t(`status.${record.status}`) }
              ),
          },
          {
            title: t('card.actions'),
            key: 'actions',
            width: 200,
            customRender: ({ record }) =>
              h(antd.Space, { size: 4 }, {
                default: () => [
                  h(
                    antd.Button,
                    {
                      type: 'link',
                      size: 'small',
                      disabled: busy.value,
                      'aria-label': t('card.addThirtyDays'),
                      onClick: () => void extendCardDays(record, 30),
                    },
                    { default: () => t('card.addThirtyDays') }
                  ),
                  h(
                    antd.Button,
                    {
                      type: 'link',
                      size: 'small',
                      disabled: busy.value,
                      'aria-label': t('common.edit'),
                      onClick: () => openEditCard(game, record),
                    },
                    { default: () => t('common.edit') }
                  ),
                  h(
                    ui.ConfirmActionButton,
                    {
                      risk: 'low',
                      tone: 'danger',
                      title: t('card.deleteConfirm', { user: record.user }),
                      type: 'link',
                      size: 'small',
                      disabled: busy.value,
                      'aria-label': t('common.delete'),
                      confirm: () => removeCard(record),
                    },
                    { default: () => t('common.delete') }
                  ),
                ],
              }),
          },
        ])

      const renderSettings = s =>
        h(
          ui.SectionCard,
          { variant: 'plain', title: t('settings.title') },
          {
            actions: () =>
              h(antd.Space, { wrap: true }, {
                default: () => [
                  h(antd.Button, {
                    loading: checking.value,
                    disabled: busy.value || testing.value,
                    onClick: () => void checkNow(),
                  }, () => t('settings.checkNow')),
                  h(antd.Button, {
                    loading: testing.value,
                    disabled: busy.value || checking.value,
                    onClick: () => void sendTestNotification(),
                  }, () => t('settings.sendTest')),
                ],
              }),
            default: () => [
              h(
                ui.SettingRow,
                { label: t('settings.enabled') },
                {
                  default: () =>
                    h(antd.Switch, {
                      checked: s.enabled,
                      disabled: busy.value,
                      onChange: toggleEnabled,
                    }),
                }
              ),
              h(
                ui.SettingRow,
                { label: t('settings.notifyTime'), hint: t('settings.notifyTimeHint') },
                {
                  default: () =>
                    h(antd.TimePicker, {
                      value: s.notifyTime,
                      valueFormat: 'HH:mm',
                      format: 'HH:mm',
                      allowClear: false,
                      disabled: busy.value,
                      style: { width: '120px' },
                      onChange: changeTime,
                    }),
                }
              ),
              h('p', { class: 'mcr-form-hint' }, t('settings.checkNowHint')),
            ],
          }
        )

      const renderGame = game =>
        h(
          ui.SectionCard,
          { key: game.uid, variant: 'sub', title: game.name },
          {
            actions: () =>
              h(antd.Space, { size: 4 }, {
                default: () => [
                  h(
                    antd.Button,
                    {
                      size: 'small',
                      disabled: busy.value,
                      onClick: () => openAddCard(game),
                    },
                    { default: () => t('card.add') }
                  ),
                  h(
                    antd.Button,
                    {
                      size: 'small',
                      type: 'text',
                      icon: h(icons.EditOutlined),
                      disabled: busy.value,
                      'aria-label': t('games.rename'),
                      onClick: () => openRenameGame(game),
                    }
                  ),
                  h(ui.ConfirmActionButton, {
                    risk: 'low',
                    tone: 'danger',
                    title: t('games.deleteConfirm', { name: game.name }),
                    type: 'text',
                    size: 'small',
                    danger: true,
                    disabled: busy.value,
                    icon: h(icons.DeleteOutlined),
                    'aria-label': t('games.delete'),
                    confirm: () => removeGame(game),
                  }),
                ],
              }),
            default: () =>
              h(antd.Table, {
                class: 'mcr-game-table',
                size: 'small',
                columns: columnsFor(game).value,
                dataSource: game.cards,
                rowKey: 'uid',
                pagination: false,
                tableLayout: 'fixed',
                scroll: { x: 800 },
              }),
          }
        )

      const renderGames = s =>
        h(
          ui.SectionCard,
          { variant: 'plain', title: t('games.title') },
          {
            actions: () =>
              h(
                antd.Button,
                {
                  type: 'primary',
                  icon: h(icons.PlusOutlined),
                  disabled: busy.value,
                  onClick: openAddGame,
                },
                { default: () => t('games.add') }
              ),
            default: () =>
              s.games.length === 0
                ? h(ui.NoData, { description: t('games.empty') })
                : s.games.map(renderGame),
          }
        )

      const renderGameModal = () =>
        h(
          ui.AppModal,
          {
            open: gameModal.value.open,
            size: 'sm',
            footer: 'confirm',
            submitting: busy.value,
            okDisabled: !gameModal.value.name.trim(),
            title: gameModal.value.mode === 'add' ? t('games.add') : t('games.rename'),
            'onUpdate:open': value => {
              gameModal.value.open = value
            },
            onOk: () => void submitGame(),
          },
          {
            default: () =>
              h(antd.Form, { layout: 'vertical' }, {
                default: () =>
                  h(antd.FormItem, { label: t('game.name') }, {
                    default: () =>
                      h(antd.Input, {
                        value: gameModal.value.name,
                        maxlength: 50,
                        placeholder: t('game.name'),
                        'onUpdate:value': value => {
                          gameModal.value.name = value
                        },
                      }),
                  }),
              }),
          }
        )

      const renderCardModal = () =>
        h(
          ui.AppModal,
          {
            open: cardModal.value.open,
            size: 'sm',
            footer: 'confirm',
            submitting: busy.value,
            okDisabled: !cardModal.value.user.trim() || cardModal.value.days == null,
            title: cardModal.value.mode === 'add' ? t('card.add') : t('card.edit'),
            'onUpdate:open': value => {
              cardModal.value.open = value
            },
            onOk: () => void submitCard(),
          },
          {
            default: () =>
              h(antd.Form, { layout: 'vertical' }, {
                default: () => [
                  h(antd.FormItem, { label: t('card.user') }, {
                    default: () =>
                      h(antd.Input, {
                        value: cardModal.value.user,
                        maxlength: 50,
                        placeholder: t('card.user'),
                        'onUpdate:value': value => {
                          cardModal.value.user = value
                        },
                      }),
                  }),
                  h(
                    antd.FormItem,
                    { label: t('card.days'), extra: t('card.daysHint') },
                    {
                      default: () => [
                        h(ui.NumberStepper, {
                          modelValue: cardModal.value.days,
                          min: 0,
                          max: 365000,
                          precision: 0,
                          ariaLabel: t('card.days'),
                          'onUpdate:modelValue': value => {
                            cardModal.value.days = value
                          },
                        }),
                        previewExpireDate.value
                          ? h('p', { class: 'mcr-expire-preview' }, t('card.expirePreview', { date: previewExpireDate.value }))
                          : null,
                        cardModal.value.mode === 'edit'
                          ? h('p', { class: 'mcr-form-hint' }, t('card.retimeHint'))
                          : null,
                      ],
                    }
                  ),
                  h(antd.FormItem, { label: t('card.note') }, {
                    default: () =>
                      h(antd.Input, {
                        value: cardModal.value.note,
                        maxlength: 100,
                        placeholder: t('card.note'),
                        'onUpdate:value': value => {
                          cardModal.value.note = value
                        },
                      }),
                  }),
                ],
              }),
          }
        )

      onMounted(() => void load())

      return () =>
        h('div', { class: 'mcr-page' }, [
          h(
            ui.StateView,
            { loading: loading.value, error: loadError.value || null, onRetry: () => void load() },
            { default: () => (state.value ? [renderSettings(state.value), renderGames(state.value)] : null) }
          ),
          renderGameModal(),
          renderCardModal(),
        ])
    },
  })
})()