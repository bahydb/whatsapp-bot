// Scheduled messages: list, search, create, edit, copy, toggle, delete and test send.

const SCHEDULE_REPEATS = [
  { key: 'once', icon: 'calendar' },
  { key: 'daily', icon: 'clock' },
  { key: 'weekly', icon: 'bell' },
  { key: 'monthly', icon: 'calendar' },
  { key: 'yearly', icon: 'calendar' },
];
const SCHEDULE_WEEKDAYS = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'];
const SCHEDULE_DAY_ORDER = [4, 5, 6, 0, 1, 2, 3]; // Friday first, matching the countdown picker
const SCHEDULE_MAX_CHATS = 50;
const SCHEDULE_PHONE_MIN = 7;

const readSchedulePhones = (text) =>
  (text || '').split(/[\r\n,;،]+/).map((number) => number.replace(/[^\d+]/g, '')).filter(Boolean);

DashboardParts.schedule = {
  async fetchScheduledMessages(mustWork = false) {
    await this.load('/api/scheduled-messages', (list) => { this.scheduledMessages = list || []; }, mustWork);
  },

  async fetchScheduleChats() {
    await this.load('/api/scheduled-messages/chats', (list) => { this.scheduleChats = list || []; });
  },

  // WhatsApp needs a moment for this, so the page does not wait for it.
  startReadingGroups() {
    this.fetchScheduleChats();
  },

  get filteredScheduled() {
    return this.scheduledMessages.filter((item) => {
      const names = (item.chats || []).map((id) => this.chatLabel(id));
      return this.isFound('schedule', [item.name, item.text, item.media_name, ...names]);
    });
  },

  get scheduleChosenFile() {
    return this.mediaList.find((file) => file.id === Number(this.scheduleForm.media_id)) || null;
  },

  // The groups the bot is in, plus the saved ones of this message: a group the bot has left can be unticked here.
  get allScheduleGroups() {
    const left = new Set(this.scheduleChats.filter((group) => group.left).map((group) => group.id));
    const known = this.scheduleChats.map((group) => group.id).filter((id) => !left.has(id));
    return [...new Set([...known, ...this.scheduleGroupsAtStart])].map((id) => ({ id, name: this.chatLabel(id), left: left.has(id) }));
  },

  get filteredScheduleGroups() {
    const wanted = this.plainText(this.scheduleChatsSearch);
    return this.allScheduleGroups.filter((group) => this.plainText(group.name).includes(wanted));
  },

  get scheduleTotalRecipients() {
    return (this.scheduleForm.groupIds?.length || 0) + (this.scheduleForm.phones?.length || 0);
  },

  // -- formatting for cards and preview -------------------------------------------------------

  chatLabel(chatId) {
    if (!chatId) return '';
    if (chatId.endsWith('@g.us')) {
      const found = this.scheduleChats.find((group) => group.id === chatId);
      return found?.name || this.t('schedGroupNoName', { end: chatId.split('@')[0].slice(-4) });
    }
    const digits = chatId.split('@')[0].replace(/^\+/, '');
    return `+${digits}`;
  },

  scheduleLocale() {
    return this.lang === 'ar' ? 'ar-u-ca-gregory-nu-latn' : 'en-GB';
  },

  formatDateOnly(saved, includeYear = true) {
    if (!saved) return '—';
    const [year, month, day] = saved.split('-').map(Number);
    if (!year || !month || !day) return saved;
    const date = new Date(Date.UTC(year, month - 1, day, 12, 0));
    const options = includeYear
      ? { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }
      : { day: 'numeric', month: 'short', timeZone: 'UTC' };
    return date.toLocaleDateString(this.scheduleLocale(), options);
  },

  niceUnix(seconds) {
    if (!seconds) return '';
    const date = new Date(Number(seconds) * 1000);
    if (Number.isNaN(date.getTime())) return '';
    const options = { dateStyle: 'medium', timeStyle: 'short' };
    if (this.settings.timezone) {
      try {
        return date.toLocaleString(this.scheduleLocale(), { ...options, timeZone: this.settings.timezone });
      } catch (e) {}
    }
    return date.toLocaleString(this.scheduleLocale(), options);
  },

  formatScheduleWhen(item) {
    const time = item.time || '12:00';
    if (item.repeat === 'daily') return this.t('schedEveryDay', { time });
    if (item.repeat === 'weekly') {
      const dayKey = SCHEDULE_WEEKDAYS[Number(item.weekday ?? 4)] || 'friday';
      return this.t('schedEveryWeek', { day: this.t(`day_${dayKey}`), time });
    }
    if (item.repeat === 'monthly') return this.t('schedEveryMonth', { day: item.day_of_month || 1, time });
    if (item.repeat === 'yearly') return this.t('schedEveryYear', { date: this.formatDateOnly(item.date, false), time });
    return this.t('schedOnceAt', { date: this.formatDateOnly(item.date, true), time });
  },

  scheduleMessagePreview(item) {
    const text = (item.text || '').split(/\r?\n---\r?\n/)[0].trim();
    if (text) return text;
    return item.media_name ? `[${item.media_name}]` : '—';
  },

  scheduleName(item) {
    return item.name || this.scheduleMessagePreview(item).slice(0, 40);
  },

  scheduleResultBadges(item) {
    const res = typeof item.last_result === 'string' ? this.readJson(item.last_result) : item.last_result;
    if (!res) return [];
    if (res.status === 'missed') return [{ text: this.t('schedMissed'), warn: true }];
    const badges = [];
    if (res.sent > 0) badges.push({ text: this.t('schedSentTo', { count: res.sent }), warn: false });
    if (Array.isArray(res.failed) && res.failed.length > 0) {
      const names = res.failed.map((id) => this.chatLabel(id)).join(', ');
      const text = res.failed.length > 2 ? this.t('schedFailed', { count: res.failed.length }) : this.t('schedNotSentTo', { names });
      badges.push({ text, warn: true });
    }
    return badges;
  },

  getScheduleBubblePreview() {
    const text = (this.scheduleForm.text || '').split(/\r?\n---\r?\n/)[0].trim();
    const file = this.scheduleChosenFile;
    if (!file) return text || '…';
    return [!this.isPicture(file) && `[${file.original_name}]`, text].filter(Boolean).join('\n') || `[${file.original_name}]`;
  },

  // -- window: state, open and close ----------------------------------------------------------

  _emptyScheduleForm() {
    return {
      id: null,
      name: '',
      repeat: 'weekly',
      time: '12:00',
      weekday: 4,
      day_of_month: 1,
      date: '',
      groupIds: [],
      phones: [],
      text: '',
      media_id: null,
      is_active: 1,
    };
  },

  _scheduleFormOf(item) {
    const form = this._emptyScheduleForm();
    form.id = item.id ?? null;
    form.name = item.name || '';
    form.repeat = item.repeat || 'weekly';
    form.time = item.time || '12:00';
    form.weekday = item.weekday ?? 4;
    form.day_of_month = item.day_of_month ?? 1;
    form.date = item.date || '';
    form.text = item.text || '';
    form.media_id = item.media_id || null;
    form.is_active = item.is_active ? 1 : 0;
    const chats = item.chats || [];
    form.groupIds = chats.filter((id) => id.endsWith('@g.us'));
    form.phones = chats.filter((id) => !id.endsWith('@g.us')).map((id) => id.split('@')[0]);
    return form;
  },

  _openScheduleModal(form, isEditing) {
    this.isEditingSchedule = isEditing;
    this.scheduleChatsSearch = '';
    this.newSchedulePhoneInput = '';
    this.scheduleErrors = {};
    this.scheduleForm = form;
    this.scheduleGroupsAtStart = [...form.groupIds];
    this.scheduleFormSnapshot = JSON.stringify(form);
    this.showScheduleModal = true;
    if (!this.tabState.media?.loaded) this.fetchMedia();
    if (!this.scheduleChats.length) this.fetchScheduleChats();
  },

  openCreateScheduleModal() {
    this._openScheduleModal(this._emptyScheduleForm(), false);
  },

  openEditScheduleModal(item) {
    this._openScheduleModal(this._scheduleFormOf(item), true);
  },

  duplicateSchedule(item) {
    this._openScheduleModal({ ...this._scheduleFormOf(item), id: null, is_active: 1 }, false);
  },

  get isScheduleChanged() {
    return JSON.stringify(this.scheduleForm) !== this.scheduleFormSnapshot || !!this.newSchedulePhoneInput.trim();
  },

  async requestCloseScheduleModal() {
    if (this.isBusy('schedule')) return;
    if (this.isScheduleChanged) {
      const discard = await this.askConfirm({
        title: this.t('unsaved'),
        message: this.t('confirmDiscardSchedule'),
        confirmLabel: this.t('discard'),
        danger: true,
      });
      if (!discard) return;
    }
    this.showScheduleModal = false;
  },

  // -- window: files and recipients -----------------------------------------------------------

  async uploadForSchedule(event) {
    const file = await this.uploadFile(event.target.files[0]);
    event.target.value = '';
    if (!file) return;
    this.scheduleForm.media_id = file.id;
    delete this.scheduleErrors.content;
  },

  toggleScheduleGroup(groupId) {
    const list = this.scheduleForm.groupIds;
    const index = list.indexOf(groupId);
    if (index >= 0) list.splice(index, 1);
    else list.push(groupId);
    delete this.scheduleErrors.chats;
  },

  addSchedulePhone() {
    const numbers = readSchedulePhones(this.newSchedulePhoneInput);
    const isTooShort = (number) => number.replace(/\D/g, '').length < SCHEDULE_PHONE_MIN;
    const added = numbers.filter((number) => !isTooShort(number)).map((number) => number.replace(/^\+/, ''));
    this.scheduleForm.phones = [...new Set([...this.scheduleForm.phones, ...added])];
    this.newSchedulePhoneInput = numbers.filter(isTooShort).join(', ');
    delete this.scheduleErrors.chats;
    if (this.newSchedulePhoneInput) this.scheduleErrors.chats = this.t('errNumberShort');
  },

  removeSchedulePhone(index) {
    this.scheduleForm.phones.splice(index, 1);
  },

  // -- save, toggle, delete, test -------------------------------------------------------------

  _findScheduleErrors() {
    const form = this.scheduleForm;
    const errors = {};
    if (!form.text.trim() && !Number(form.media_id)) errors.content = this.t('schedErrContent');
    if (!form.time) errors.time = this.t('schedErrTime');
    if ((form.repeat === 'once' || form.repeat === 'yearly') && !form.date) errors.date = this.t('schedErrDate');
    const total = this.scheduleTotalRecipients;
    if (this.newSchedulePhoneInput.trim()) errors.chats = this.t('errNumberShort');
    else if (total === 0) errors.chats = this.t('schedErrChats');
    else if (total > SCHEDULE_MAX_CHATS) errors.chats = this.t('schedErrTooManyChats');
    return errors;
  },

  async saveSchedule() {
    this.addSchedulePhone();
    this.scheduleErrors = this._findScheduleErrors();
    if (Object.keys(this.scheduleErrors).length) {
      await this.$nextTick();
      const error = document.querySelector('#scheduleForm .error:not([style*="none"])');
      if (error) bringIntoView(error, { block: 'center' });
      return;
    }

    const form = this.scheduleForm;
    const body = {
      name: form.name.trim(),
      repeat: form.repeat,
      time: form.time,
      weekday: form.repeat === 'weekly' ? Number(form.weekday) : null,
      day_of_month: form.repeat === 'monthly' ? Math.min(31, Math.max(1, parseInt(form.day_of_month, 10) || 1)) : null,
      date: form.repeat === 'once' || form.repeat === 'yearly' ? form.date : '',
      chats: [...form.groupIds, ...form.phones],
      text: form.text,
      media_id: Number(form.media_id) || 0,
      is_active: form.is_active ? 1 : 0,
    };

    await this.work('schedule', this.t('errSave'), async () => {
      if (this.isEditingSchedule && form.id) {
        await this.api(`/api/scheduled-messages/${form.id}`, { method: 'PUT', body });
      } else {
        await this.api('/api/scheduled-messages', { method: 'POST', body });
      }
      this.addToast(this.t('saved'));
      this.showScheduleModal = false;
      await this.fetchScheduledMessages();
    });
  },

  async toggleSchedule(id) {
    const item = this.scheduledMessages.find((entry) => entry.id === id);
    if (!item) return;
    const before = item.is_active;
    await this.work(`schedule${id}`, this.t('errSave'), async () => {
      item.is_active = before ? 0 : 1;
      try {
        const res = await this.api(`/api/scheduled-messages/${id}/toggle`, { method: 'PATCH' });
        item.is_active = res.is_active;
        item.next_at = res.next_at;
      } catch (e) {
        item.is_active = before;
        throw e;
      }
    });
  },

  async deleteSchedule(id) {
    const item = this.scheduledMessages.find((entry) => entry.id === id);
    if (!item) return;
    const question = this.t('confirmDeleteSchedule', { name: this.scheduleName(item) });
    if (!(await this.confirmDanger(this.t('delete'), question))) return;
    await this.work(`schedule${id}`, this.t('errDelete'), async () => {
      await this.api(`/api/scheduled-messages/${id}`, { method: 'DELETE' });
      this.scheduledMessages = this.scheduledMessages.filter((entry) => entry.id !== id);
      this.addToast(this.t('deleted'));
    });
  },

  async sendTestSchedule() {
    if (this.isScheduleChanged) return void this.addToast(this.t('schedSaveFirst'), 'error'); // the saved text is sent
    await this.work('scheduleTest', this.t('errRequestFailed'), async () => {
      await this.api(`/api/scheduled-messages/${this.scheduleForm.id}/test`, { method: 'POST' });
      this.addToast(this.t('schedTestSent'));
    });
  },
};
