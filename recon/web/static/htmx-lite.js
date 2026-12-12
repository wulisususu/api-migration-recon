/*
 * htmx 的一个小子集，属性写法和 htmx 相同，以后可以直接换成真正的 htmx（放进 static/，不走 CDN）。
 * 支持：hx-post（按钮点击、表单提交）、hx-vals、hx-confirm、hx-target（含继承的 "this"）、
 * hx-swap="innerHTML"，以及响应头 HX-Redirect。请求一律带 HX-Request: true。
 */
(function () {
  function findTarget(el) {
    var node = el;
    while (node && node !== document) {
      var t = node.getAttribute && node.getAttribute("hx-target");
      if (t) return t === "this" ? node : document.querySelector(t);
      node = node.parentNode;
    }
    return null;
  }

  function send(el, params) {
    var question = el.getAttribute("hx-confirm");
    if (question && !window.confirm(question)) return;
    var vals = el.getAttribute("hx-vals");
    if (vals) {
      var obj = JSON.parse(vals);
      Object.keys(obj).forEach(function (k) { params.set(k, obj[k]); });
    }
    var target = findTarget(el);
    el.setAttribute("aria-busy", "true");
    fetch(el.getAttribute("hx-post"), {
      method: "POST",
      headers: { "HX-Request": "true", "Content-Type": "application/x-www-form-urlencoded" },
      body: params.toString()
    }).then(function (resp) {
      var redirect = resp.headers.get("HX-Redirect");
      if (redirect) { window.location.href = redirect; return; }
      return resp.text().then(function (html) {
        if (!resp.ok) { window.alert("操作没有成功：" + resp.status); return; }
        if (target) {
          var y = window.scrollY;
          target.innerHTML = html;
          window.scrollTo(0, y);
        }
      });
    }).catch(function (err) {
      window.alert("请求失败：" + err);
    }).finally(function () {
      el.removeAttribute("aria-busy");
    });
  }

  document.addEventListener("click", function (e) {
    var el = e.target.closest("[hx-post]");
    if (!el || el.tagName === "FORM") return;
    e.preventDefault();
    send(el, new URLSearchParams());
  });

  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (!form.hasAttribute("hx-post")) return;
    e.preventDefault();
    send(form, new URLSearchParams(new FormData(form)));
  });
})();
