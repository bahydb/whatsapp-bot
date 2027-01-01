// Light or dark, Arabic or English. Both are remembered in this browser; index.html reads them at the start.

DashboardParts.theme = {
  toggleTheme() {
    this.smoothly(() => {
      this.theme = this.theme === 'dark' ? 'light' : 'dark';
      localStorage.setItem('waha_theme', this.theme);
      document.documentElement.classList.toggle('dark', this.theme === 'dark');
    });
  },

  toggleLanguage() {
    this.smoothly(() => {
      this.lang = this.lang === 'en' ? 'ar' : 'en';
      localStorage.setItem('waha_lang', this.lang);
      document.documentElement.lang = this.lang;
      document.documentElement.dir = this.lang === 'ar' ? 'rtl' : 'ltr'; // Arabic is read from right to left
    });
  },
};
