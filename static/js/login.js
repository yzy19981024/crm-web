function toast(msg, type) {
  var box = document.getElementById('toastbox');
  var el = document.createElement('div');
  el.className = 'toast ' + (type || '');
  el.textContent = msg;
  box.appendChild(el);
  setTimeout(function () { el.remove(); }, 3200);
}
function LTab(tab) {
  document.querySelectorAll('.ltabs .t').forEach(function (t) { t.classList.toggle('on', t.dataset.tab === tab); });
  document.getElementById('loginForm').classList.toggle('hidden', tab !== 'login');
  document.getElementById('regForm').classList.toggle('hidden', tab !== 'reg');
  document.getElementById('formTitle').textContent = tab === 'login' ? '欢迎回来 👋' : '创建新账号';
  document.getElementById('formSub').textContent = tab === 'login' ? '登录你的客户管理系统账号' : '注册销售账号，开始管理你的客户';
}
async function post(url, data) {
  var r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) });
  var d = await r.json().catch(function () { return {}; });
  if (!r.ok) throw new Error(d.detail || '请求失败');
  return d;
}
async function doLogin(e) {
  e.preventDefault();
  var f = e.target, err = document.getElementById('loginErr');
  err.textContent = '';
  try {
    await post('/api/auth/login', { username: f.username.value.trim(), password: f.password.value });
    location.href = '/';
  } catch (ex) { err.textContent = ex.message; }
}
async function doRegister(e) {
  e.preventDefault();
  var f = e.target, err = document.getElementById('regErr');
  err.textContent = '';
  try {
    await post('/api/auth/register', { username: f.username.value.trim(), display_name: f.display_name.value, password: f.password.value });
    location.href = '/';
  } catch (ex) { err.textContent = ex.message; }
}
