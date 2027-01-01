// The start values of the dashboard. Its functions are in the other files; botApp() puts everything together for Alpine.js.
function botApp() {
  const page = document.documentElement; // index.html has already chosen the language and the colours
  const state = {
    lang: page.lang,
    theme: page.classList.contains('dark') ? 'dark' : 'light',
    toasts: [],
    confirmModal: { open: false, title: '', message: '', confirmLabel: '', danger: false, _resolve: null },
    changesMade: 0, // counts what was sent to the server, see load() in helpers.js
    busy: {}, // what is running right now, like { settings: true }. Ask with isBusy('settings')
    searchTexts: { commands: '', schedule: '', messages: '', media: '' }, // what is in the search fields
    searchQueries: { commands: '', schedule: '', messages: '', media: '' }, // the same a moment later: what the lists show

    // Login and pages
    checkingLogin: true,
    authenticated: false,
    currentUsername: '',
    showPassword: false,
    showNewPassword: false,
    showOldPassword: false,
    loginError: '',
    loginForm: { username: '', password: '' },
    credForm: { old_password: '', new_username: '', new_password: '' },
    connectionLost: false,
    currentTab: 'overview',
    showMobileMoreSheet: false,
    tabState: {},
    firstStepsHidden: localStorage.getItem('waha_first_steps') === 'hidden',

    // WhatsApp connection and QR code
    wahaStatus: { online: false, status: '', session_name: '', phone: '', push_name: '', engine: '' },
    showQrModal: false,
    qrDataUrl: '',
    qrError: '',
    qrCountdown: 0,

    // Settings: what the fields show, and what the server has saved
    settings: { bot_enabled: true },
    savedSettings: {},
    featureTab: 'stickers',
    newGeminiApiKey: '',
    showGeminiKey: false,
    geminiTestResult: null,
    transcriptionHistory: [],
    ownerProtectStickerMediaId: '',
    ytLiveLoginActive: false,
    ytNovncUrl: '',
    newInstagramLogin: '',
    showInstagramLogin: false,

    // Custom commands
    commands: [],
    commandTypeFilter: 'all',
    commandsLimit: 60, // only so many cards are drawn; "Show more" adds the next ones
    showCommandModal: false,
    isEditing: false,
    commandForm: DashboardParts.commands._emptyCommandForm(),
    commandFormSnapshot: '',
    commandErrors: {},
    newAllowedNumberInput: '',

    // Scheduled messages
    scheduledMessages: [],
    scheduleChats: [],
    scheduleGroupsAtStart: [],
    scheduleChatsSearch: '',
    showScheduleModal: false,
    isEditingSchedule: false,
    scheduleForm: DashboardParts.schedule._emptyScheduleForm(),
    scheduleFormSnapshot: '',
    scheduleErrors: {},
    newSchedulePhoneInput: '',

    // Bot texts and built-in commands
    messagesSubTab: 'commands',
    systemCategoryFilter: 'all',
    newTriggerInputs: {},
    botMessages: { section_silence: { error: false, system: false }, commands: [], errors: [], system: [] },

    // Media library and blacklist
    mediaList: [],
    mediaLimit: 60,
    storageInfo: {},
    blacklist: [],
    blacklistLimit: 60,
    manualBanPhone: '',
    manualBanReason: '',
  };

  // defineProperties and not Object.assign: it keeps "get visibleCommands()" a function that is asked again every time.
  for (const part of Object.values(DashboardParts)) {
    Object.defineProperties(state, Object.getOwnPropertyDescriptors(part));
  }
  return state;
}
