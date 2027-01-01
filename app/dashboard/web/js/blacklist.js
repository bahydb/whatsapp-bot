// The blacklist: numbers the bot never answers.

DashboardParts.blacklist = {
  async fetchBlacklist(mustWork = false) {
    await this.load('/api/blacklist', (list) => { this.blacklist = list || []; }, mustWork);
  },

  async addManualBan() {
    const phone = this.manualBanPhone.trim();
    if (!phone) return;
    await this.work('ban', this.t('errSave'), async () => {
      const reason = this.manualBanReason.trim() || this.t('bannedHere');
      await this.api('/api/blacklist', { method: 'POST', body: { phone_number: phone, reason } });
      this.addToast(this.t('banned'));
      this.manualBanPhone = '';
      this.manualBanReason = '';
      await this.fetchBlacklist();
    });
  },

  async removeBan(id, phone) {
    if (!(await this.confirmDanger(this.t('unbanBtn'), this.t('confirmUnban', { phone })))) return;
    await this.work(`ban${id}`, this.t('errDelete'), async () => {
      await this.api(`/api/blacklist/${id}`, { method: 'DELETE' });
      this.blacklist = this.blacklist.filter((item) => item.id !== id);
      this.addToast(this.t('unbanned'));
    });
  },
};
