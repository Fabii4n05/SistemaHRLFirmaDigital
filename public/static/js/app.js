/* HRL Digital – comportamiento común: notificaciones en tiempo real, consulta de DNI y utilidades */
(function () {
  "use strict";
  const HRL = window.HRL || {};
  window.HRL = HRL;

  // ---------- utilidades
  HRL.esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  HRL.iniciales = (nombre) => (nombre || "").split(/\s+/).filter((p) => /^[A-Za-zÁÉÍÓÚÑáéíóúñ]/.test(p)).slice(0, 2).map((p) => p[0]).join("").toUpperCase() || "?";
  HRL.post = (url, datos) => fetch(url, {
    method: "POST", credentials: "same-origin",
    headers: { "X-CSRF-Token": HRL.csrf, "Content-Type": "application/json" }, body: JSON.stringify(datos || {}),
  }).then((r) => r.json());
  HRL.hace = (iso) => {
    if (!iso) return "";
    const seg = (Date.now() - new Date(iso).getTime()) / 1000 + (HRL.desfase || 0);
    if (seg < 60) return "hace un momento";
    if (seg < 3600) return `hace ${Math.floor(seg / 60)} min`;
    if (seg < 86400) return `hace ${Math.floor(seg / 3600)} h`;
    return new Date(iso).toLocaleDateString("es-PE");
  };

  // Consulta de DNI (pacientes del hospital y RENIEC). Devuelve la respuesta JSON del servidor.
  HRL.consultarDNI = async (url) => {
    try {
      const r = await fetch(url, { credentials: "same-origin", headers: { Accept: "application/json" } });
      if (r.status === 401) { location.reload(); return { ok: false }; }
      return await r.json();
    } catch (e) {
      return { ok: false, mensaje: "No se pudo consultar. Revise su conexión." };
    }
  };
  HRL.etiquetaFuente = (f, proveedor) => ({
    LOCAL: '<span class="fuente fuente-local">Paciente registrado</span>',
    RENIEC: `<span class="fuente fuente-reniec">RENIEC</span>${proveedor ? ` <small class="text-muted">vía ${HRL.esc(proveedor)}</small>` : ""}`,
  }[f] || "");
  // Fecha de nacimiento, edad y sexo SOLO si el proveedor los devolvió; si no, no se muestra nada.
  HRL.edad = (iso) => {
    const n = new Date(iso + "T00:00:00"), h = new Date();
    let e = h.getFullYear() - n.getFullYear();
    if (h.getMonth() < n.getMonth() || (h.getMonth() === n.getMonth() && h.getDate() < n.getDate())) e--;
    return e;
  };
  HRL.datosExtra = (r) => {
    let t = "";
    if (r.fecha_nacimiento && /^\d{4}-\d{2}-\d{2}$/.test(r.fecha_nacimiento)) {
      const [a, m, d] = r.fecha_nacimiento.split("-");
      t += ` · Nació el ${d}/${m}/${a} (${HRL.edad(r.fecha_nacimiento)} años)`;
    }
    if (r.sexo === "F" || r.sexo === "M") t += r.sexo === "F" ? " · Femenino" : " · Masculino";
    return t;
  };

  // ---------- mostrar / ocultar clave y medidor de seguridad
  document.querySelectorAll("[data-ver-clave]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const campo = document.getElementById(btn.dataset.verClave);
      const ver = campo.type === "password";
      campo.type = ver ? "text" : "password";
      btn.innerHTML = ver ? '<i class="bi bi-eye-slash"></i>' : '<i class="bi bi-eye"></i>';
    });
  });
  document.querySelectorAll("[data-medidor]").forEach((campo) => {
    const barra = document.getElementById(campo.dataset.medidor);
    const reglas = document.querySelectorAll(`[data-regla-de="${campo.id}"]`);
    const minimo = parseInt(campo.dataset.minimo || "10", 10);
    const evaluar = () => {
      const v = campo.value;
      const ok = { largo: v.length >= minimo, letras: /[A-Za-zÁÉÍÓÚáéíóúÑñ]/.test(v), numeros: /\d/.test(v), simbolo: /[^A-Za-z0-9]/.test(v) };
      reglas.forEach((li) => li.classList.toggle("ok", !!ok[li.dataset.regla]));
      const puntos = Object.values(ok).filter(Boolean).length + (v.length >= minimo + 4 ? 1 : 0);
      const colores = ["#E5484D", "#E5484D", "#F59E0B", "#EAB308", "#22C55E", "#15803D"];
      if (barra) { barra.style.width = `${Math.min(100, puntos * 20)}%`; barra.style.background = colores[puntos]; }
    };
    campo.addEventListener("input", evaluar);
    evaluar();
  });

  // ---------- confirmaciones
  document.querySelectorAll("form[data-confirmar]").forEach((f) => {
    f.addEventListener("submit", (e) => { if (!confirm(f.dataset.confirmar)) e.preventDefault(); });
  });
  document.querySelectorAll("form[data-espera]").forEach((f) => {
    f.addEventListener("submit", (e) => {
      setTimeout(() => {  // si otro script canceló el envío, no se bloquea el botón
        if (e.defaultPrevented) return;
        const b = f.querySelector("button[type=submit],button:not([type])");
        if (b) { b.disabled = true; b.innerHTML = `<span class="spinner-border spinner-border-sm me-2"></span>${f.dataset.espera}`; }
      }, 0);
    });
  });
  if (window.bootstrap) document.querySelectorAll('[data-bs-toggle="tooltip"]').forEach((el) => new bootstrap.Tooltip(el));

  // ---------- notificaciones
  const campana = document.getElementById("campana");
  if (!campana) return;
  const contador = document.getElementById("contador-notif");
  const lista = document.getElementById("lista-notif");
  const estadoRT = document.getElementById("estado-rt");
  let ultimoId = null;
  let sondeo = null;

  function pintar(datos) {
    const n = datos.pendientes || 0;
    contador.textContent = n > 99 ? "99+" : n;
    contador.classList.toggle("d-none", n === 0);
    document.title = (n ? `(${n}) ` : "") + document.title.replace(/^\(\d+\+?\)\s/, "");
    if (!datos.items.length) {
      lista.innerHTML = '<div class="vacio"><i class="bi bi-bell-slash"></i>No tiene notificaciones.</div>';
      return;
    }
    lista.innerHTML = datos.items.map((x) => `
      <a class="notif ${x.leida ? "" : "no-leida"}" href="/notificaciones/${x.id}">
        <span class="ic"><i class="bi ${HRL.esc(x.icono)}"></i></span>
        <span class="flex-grow-1"><span class="t d-block">${HRL.esc(x.titulo)}</span>
          <span class="m d-block">${HRL.esc(x.mensaje)}</span><span class="f d-block">${HRL.hace(x.fecha)}</span></span>
        ${x.leida ? "" : '<span class="punto"></span>'}
      </a>`).join("");
  }

  function avisar(x) {
    const cont = document.getElementById("toasts");
    if (!cont || !window.bootstrap) return;
    const el = document.createElement("div");
    el.className = "toast toast-hrl";
    el.setAttribute("role", "status");
    el.innerHTML = `<div class="toast-header"><i class="bi ${HRL.esc(x.icono)} me-2"></i><strong class="me-auto">${HRL.esc(x.titulo)}</strong>
      <small>ahora</small><button type="button" class="btn-close btn-close-white ms-2" data-bs-dismiss="toast" aria-label="Cerrar"></button></div>
      <div class="toast-body">${HRL.esc(x.mensaje)}<div class="mt-2"><a class="btn btn-primary btn-sm" href="/notificaciones/${x.id}">Revisar</a></div></div>`;
    cont.appendChild(el);
    new bootstrap.Toast(el, { delay: 9000 }).show();
    el.addEventListener("hidden.bs.toast", () => el.remove());
  }

  async function actualizar(conAviso) {
    try {
      const r = await fetch("/api/notificaciones", { credentials: "same-origin" });
      if (r.status === 401) { location.href = "/login"; return; }
      const datos = await r.json();
      const maxId = datos.items.length ? datos.items[0].id : 0;
      if (conAviso && ultimoId !== null && maxId > ultimoId) {
        datos.items.filter((x) => x.id > ultimoId && !x.leida).slice(0, 3).reverse().forEach(avisar);
        campana.classList.remove("campana-anim"); void campana.offsetWidth; campana.classList.add("campana-anim");
      }
      ultimoId = maxId;
      pintar(datos);
    } catch (e) { /* sin conexión: se reintenta en la próxima consulta */ }
  }

  document.getElementById("leer-todas")?.addEventListener("click", async (e) => {
    e.preventDefault();
    await HRL.post("/api/notificaciones/leer-todas");
    actualizar(false);
  });

  function iniciarSondeo(segundos) {
    if (sondeo) clearInterval(sondeo);
    sondeo = setInterval(() => actualizar(true), segundos * 1000);
  }
  function estado(on, texto) {
    if (!estadoRT) return;
    estadoRT.classList.toggle("on", on);
    estadoRT.querySelector("span.txt").textContent = texto;
  }

  actualizar(false);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) actualizar(true); });

  // Tiempo real con Supabase Realtime (Broadcast). Si no está configurado o falla, se consulta cada 15 s.
  if (HRL.realtime && window.supabase) {
    try {
      const cliente = window.supabase.createClient(HRL.realtime.url, HRL.realtime.key, { auth: { persistSession: false } });
      cliente.channel(HRL.realtime.canal)
        .on("broadcast", { event: "nueva" }, () => actualizar(true))
        .subscribe((st) => {
          if (st === "SUBSCRIBED") { estado(true, "Tiempo real activo"); iniciarSondeo(120); }
          else if (st === "CHANNEL_ERROR" || st === "TIMED_OUT" || st === "CLOSED") { estado(false, "Actualización cada 15 s"); iniciarSondeo(15); }
        });
      iniciarSondeo(15);
    } catch (e) { estado(false, "Actualización cada 15 s"); iniciarSondeo(15); }
  } else {
    estado(false, "Actualización cada 15 s");
    iniciarSondeo(15);
  }
})();
