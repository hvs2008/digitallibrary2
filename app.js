const themeButton=document.getElementById('themeToggle');
function applyTheme(theme){document.documentElement.dataset.theme=theme;localStorage.setItem('bookshare-theme',theme);if(themeButton){themeButton.innerHTML=theme==='dark'?'<i class="fa-solid fa-sun"></i>':'<i class="fa-solid fa-moon"></i>';themeButton.setAttribute('aria-label',theme==='dark'?'Switch to light theme':'Switch to dark theme');}}
applyTheme(localStorage.getItem('bookshare-theme')||'light');
if(themeButton){themeButton.addEventListener('click',()=>applyTheme(document.documentElement.dataset.theme==='dark'?'light':'dark'));}
document.querySelectorAll('.flash').forEach(el=>setTimeout(()=>{el.style.opacity='0';setTimeout(()=>el.remove(),350)},5500));
