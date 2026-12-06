import { createRouter, createWebHistory } from "vue-router";
import HomeView from "@/views/HomeView.vue";
import ErrorView from "@/views/ErrorView.vue";
import LiveView from "@/views/LiveView.vue";
import SandoView from "@/views/SandoView.vue";

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: "/", name: "home", component: HomeView },
    { path: "/live", name: "live", component: LiveView },
    { path: "/sando", name: "sando", component: SandoView },
    { path: "/error", name: "error", component: ErrorView },
    { path: "/:pathMatch(.*)*", redirect: { name: "error" } },
  ],
});

router.onError((error) => {
  console.error("Navigation failed", error);
  void router.replace({ name: "error" });
});

export default router;
