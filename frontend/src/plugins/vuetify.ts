import { createVuetify } from "vuetify";
import * as components from "vuetify/components";
import * as directives from "vuetify/directives";
import { aliases, mdi } from "vuetify/iconsets/mdi";

export default createVuetify({
  components,
  directives,
  icons: { defaultSet: "mdi", aliases, sets: { mdi } },
  defaults: {
    VBtn: { rounded: "lg", variant: "flat" },
    VCard: { rounded: "xl", variant: "outlined" },
    VTextField: { variant: "outlined", density: "compact", hideDetails: "auto" },
    VSelect: { variant: "outlined", density: "compact", hideDetails: "auto" },
  },
  theme: {
    defaultTheme: "firewall",
    themes: {
      firewall: {
        dark: true,
        colors: {
          background: "#101820",
          surface: "#18232e",
          "surface-variant": "#253442",
          primary: "#70d6b3",
          secondary: "#91b5d5",
          success: "#70d6b3",
          warning: "#eac07a",
          error: "#f19797",
          "on-background": "#e4edf3",
          "on-surface": "#e4edf3",
        },
      },
    },
  },
});
