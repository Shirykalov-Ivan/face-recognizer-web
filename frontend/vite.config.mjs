export default {
  server: {
    host: "127.0.0.1",
    proxy: { "/api": "http://127.0.0.1:" + (process.env.API_PORT ?? "8000") },
  },
  build: {
    rollupOptions: {
      onwarn(warning, report) {
        if (
          warning.code === "MODULE_LEVEL_DIRECTIVE" &&
          warning.message.includes("use client") &&
          warning.id?.includes("@tanstack/")
        )
          return;
        report(warning);
      },
    },
  },
};
