<template>
  <v-app>
    <v-main>
      <nav
        class="app-shell pb-0"
        aria-label="Drop viewer pages"
      >
        <v-tabs :model-value="$route.name">
          <v-tab
            value="home"
            to="/"
          >
            Patterns
          </v-tab>
          <v-tab
            value="live"
            to="/live"
          >
            Live drops
          </v-tab>
          <v-tab
            value="sando"
            to="/sando"
          >
            Sando imports
          </v-tab>
        </v-tabs>
      </nav>
      <router-view />
    </v-main>
  </v-app>
</template>
