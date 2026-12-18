// The script that applies the saved mode before the page is drawn, so that a dark page does
// not flash white. Apart from theme.ts, which has React hooks: the layout is a server
// component.

export const THEME_KEY = "theme";

export const THEME_SCRIPT = `try{var t=localStorage.getItem("${THEME_KEY}");if(t==="dark"||(!t&&matchMedia("(prefers-color-scheme: dark)").matches))document.documentElement.classList.add("dark")}catch(e){}`;
