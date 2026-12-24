# ONE web experience
Four HTML entry pages: public landing, school registration, shared secure sign-in and role-aware portal. Role access is derived only from authenticated server state. The role parameter in a portal URL is decorative; the server decides actual access.

## Design system
- Manrope display, Inter interface, Roboto tabular text. Fonts are locally bundled with original OFL license files.
- Original school dashboard vector artwork and locally bundled GSAP 3.15.1 for entrance sequences; CSS motion for loading indicators and floating vector details. All motion respects reduced motion.
- Desktop persistent sidebar, mobile off-canvas navigation plus quick nav, optional dark mode saved as a device preference. Keyboard focus, accessible labels, semantic tables, safe form submission, no sensitive state in local storage.
- Primary inspiration: Material 3 responsive scaffold (https://m3.material.io/m3/pages/scaffold), MDN reduced motion guidance (https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/At-rules/@media/prefers-reduced-motion). No template or external runtime scripts copied.
- Role-aware pages expose only sections meaningful to the user role. Server-side authorization protects all actual data. Temporary credentials shown in an ephemeral dialog and cleared on close.
- Core modules in `web/js/pages/core.js`, academic, exams, operations, and communications separately imported by view. Each module exports a `views` object with async view functions taking the context supplied by the portal.
- Shared context: `root, api(path, {method, body}), user, school, esc, toast, navigate, formatDate, icon, roleLabel, navItems, render, refreshUser`. All modifying requests send X-One-Action: 1 with same-origin credentials. Input/error text escaped or assigned as textContent. 
