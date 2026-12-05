const MODES = {
  cool: ["制冷", "mdi:snowflake"],
  heat: ["制热", "mdi:white-balance-sunny"],
  dry: ["除湿", "mdi:water-outline"],
  fan_only: ["送风", "mdi:fan"],
  auto: ["自动", "mdi:autorenew"],
};
const FAN_LABELS = {
  auto: "自动", min: "微风", low: "低风", medium: "中风",
  high: "高风", max: "强风", mute: "静音", quiet: "静音",
};
const escapeHtml = (value) => String(value ?? "").replace(
  /[&<>"']/g, (character) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[character],
);
const available = (state) => state && !["unknown", "unavailable"].includes(state.state);
const numeric = (value) => typeof value === "number" && Number.isFinite(value);

class PanasonicRemoteCard extends HTMLElement {
  static getConfigElement() {
    return document.createElement("panasonic-remote-card-editor");
  }

  static getStubConfig() {
    return { device_id: "", name: "空调遥控器" };
  }

  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._draft = {};
    this._dirty = new Set();
    this._pending = false;
    this._message = "";
    this._error = false;
    this.shadowRoot.addEventListener("click", (event) => this._handleClick(event));
  }

  setConfig(config) {
    if (typeof config.device_id !== "string" || !config.device_id.trim()) {
      throw new Error("请配置非空的 device_id（可在空调实体属性中查看）。");
    }
    this._config = { ...config, name: config.name || "空调遥控器" };
    this._draft = {};
    this._dirty.clear();
    this._message = "";
    this.render();
  }

  set hass(hass) {
    this._hass = hass;
    this.render();
  }

  get hass() {
    return this._hass;
  }

  getCardSize() {
    return 9;
  }

  _entities() {
    const result = {};
    for (const state of Object.values(this._hass?.states || {})) {
      if (state.attributes.device_id !== this._config.device_id) continue;
      if (state.entity_id.startsWith("climate.")) result.climate = state;
      if (!state.entity_id.startsWith("select.")) continue;
      if (state.attributes.field === "portraitWindSet") result.portrait = state;
      if (state.attributes.field === "orientationWindSet") result.orientation = state;
    }
    return result;
  }

  _syncDraftFromStates() {
    const { climate, portrait, orientation } = this._entities();
    const current = {};
    if (available(climate)) {
      current.turn_on = climate.state !== "off";
      if (climate.attributes.hvac_modes?.includes(climate.state) && climate.state !== "off") {
        current.hvac_mode = climate.state;
      }
      if (numeric(climate.attributes.temperature)) {
        current.target_temperature = climate.attributes.temperature;
      }
      if (climate.attributes.fan_modes?.includes(climate.attributes.fan_mode)) {
        current.wind_set = climate.attributes.fan_mode;
      }
    }
    if (available(portrait) && portrait.attributes.options?.includes(portrait.state)) {
      current.portrait_wind = portrait.state;
    }
    if (available(orientation) && orientation.attributes.options?.includes(orientation.state)) {
      current.orientation_wind = orientation.state;
    }
    for (const [key, value] of Object.entries(current)) {
      if (!this._dirty.has(key)) this._draft[key] = value;
    }
  }

  _edit(key, value) {
    this._draft[key] = value;
    this._dirty.add(key);
    this._message = "";
    this.render();
  }

  _temperatureRange(climate) {
    return {
      min: numeric(climate?.attributes.min_temp) ? climate.attributes.min_temp : 16,
      max: numeric(climate?.attributes.max_temp) ? climate.attributes.max_temp : 30,
      step: numeric(climate?.attributes.target_temp_step) && climate.attributes.target_temp_step > 0
        ? climate.attributes.target_temp_step : 1,
    };
  }

  _handleClick(event) {
    const button = event.target.closest("button");
    if (!button || button.disabled || this._pending) return;
    const { action, field, index } = button.dataset;
    if (action === "apply") {
      this._apply();
    } else if (action === "power") {
      this._edit("turn_on", !this._draft.turn_on);
    } else if (action === "temperature") {
      const { climate } = this._entities();
      const { min, max, step } = this._temperatureRange(climate);
      const value = numeric(this._draft.target_temperature) ? this._draft.target_temperature : 26;
      this._edit("target_temperature", Number(Math.max(min, Math.min(max, value + Number(index) * step)).toFixed(2)));
    } else if (action === "option") {
      const { climate, portrait, orientation } = this._entities();
      const options = {
        hvac_mode: climate?.attributes.hvac_modes?.filter((mode) => MODES[mode]),
        wind_set: climate?.attributes.fan_modes,
        portrait_wind: portrait?.attributes.options,
        orientation_wind: orientation?.attributes.options,
      }[field] || [];
      const value = options[Number(index)];
      if (value !== undefined) this._edit(field, value);
    }
  }

  async _apply() {
    if (this._pending) return;
    this._pending = true;
    this._message = "";
    const deviceId = this._config.device_id;
    const payload = { device_id: deviceId };
    for (const key of ["turn_on", "hvac_mode", "target_temperature", "wind_set", "portrait_wind", "orientation_wind"]) {
      if (this._draft[key] !== undefined && this._draft[key] !== null) payload[key] = this._draft[key];
    }
    this.render();
    try {
      await this._hass.callService("panasonic_smart_china", "apply_preset", payload);
      if (this._config.device_id === deviceId) {
        this._message = "已应用";
        this._error = false;
      }
    } catch (error) {
      if (this._config.device_id === deviceId) {
        this._message = `应用失败：${error?.message || "请检查设备连接后重试"}`;
        this._error = true;
      }
    } finally {
      this._pending = false;
      this.render();
    }
  }

  _group(title, field, options, labels, enabled) {
    return `<section class="zone"><h3>${title}</h3><div class="options">
      ${options.length ? options.map((value, index) => {
        const mode = field === "hvac_mode" ? MODES[value] : null;
        return `<button type="button" class="option ${this._draft[field] === value ? "selected" : ""}"
          data-action="option" data-field="${field}" data-index="${index}" data-control="${field}-${index}"
          aria-pressed="${this._draft[field] === value}" ${!enabled || this._pending ? "disabled" : ""}>
          ${mode ? `<ha-icon icon="${mode[1]}"></ha-icon>` : ""}
          <span>${escapeHtml(labels(value))}</span></button>`;
      }).join("") : '<span class="muted">此设备未提供此功能</span>'}
    </div></section>`;
  }

  render() {
    if (!this._config || !this._hass) return;
    this._syncDraftFromStates();
    const { climate, portrait, orientation } = this._entities();
    const enabled = Boolean(available(climate));
    const attributes = climate?.attributes || {};
    const modes = (attributes.hvac_modes || []).filter((mode) => MODES[mode]);
    const { min, max } = this._temperatureRange(climate);
    const temperature = this._draft.target_temperature;
    const focus = this.shadowRoot.activeElement?.dataset.control;
    const disabled = !enabled || this._pending;
    this.shadowRoot.innerHTML = `
      <style>
        :host { display: block; color: var(--primary-text-color); }
        * { box-sizing: border-box; }
        ha-card { overflow: hidden; background: var(--card-background-color); }
        .remote { max-width: 460px; margin: auto; padding: 24px; }
        header { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; margin-bottom: 22px; }
        h2 { font: inherit; font-size: 20px; font-weight: 600; margin: 0 0 7px; overflow-wrap: anywhere; }
        .eyebrow { font-size: 11px; letter-spacing: 3px; color: var(--secondary-text-color); margin-bottom: 8px; }
        .muted, .room { color: var(--secondary-text-color); font-size: 13px; line-height: 1.6; }
        button { font: inherit; cursor: pointer; color: inherit; -webkit-tap-highlight-color: transparent; }
        button:focus-visible { outline: 3px solid var(--primary-color); outline-offset: 3px; }
        button:disabled { cursor: not-allowed; opacity: .4; }
        button:not(:disabled):active { transform: scale(.96); }
        .power { flex: 0 0 56px; height: 56px; border-radius: 50%; border: 1px solid var(--divider-color); background: var(--secondary-background-color, var(--card-background-color)); }
        .power.selected { background: var(--primary-color); color: var(--text-primary-color, white); border-color: transparent; box-shadow: 0 4px 14px rgb(0 0 0 / .12); }
        .display { padding: 20px; border-radius: 20px; background: var(--secondary-background-color, var(--card-background-color)); border: 1px solid var(--divider-color); }
        .display-top { display: flex; justify-content: space-between; gap: 10px; color: var(--secondary-text-color); font-size: 12px; }
        .status { color: var(--primary-color); }
        .temperature { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-top: 14px; }
        .adjust { width: 46px; height: 46px; flex-shrink: 0; border: 1px solid var(--divider-color); border-radius: 50%; background: var(--card-background-color); font-size: 26px; }
        .value { font-size: clamp(40px, 12vw, 64px); font-weight: 300; letter-spacing: -3px; font-variant-numeric: tabular-nums; line-height: 1.2; }
        .unit { font-size: 19px; letter-spacing: 0; vertical-align: top; margin-left: 4px; }
        .temperature-caption { text-align: center; color: var(--secondary-text-color); font-size: 12px; margin-top: 8px; }
        .zone { padding: 18px 0; border-bottom: 1px solid var(--divider-color); }
        h3 { margin: 0 0 12px; font-size: 13px; font-weight: 500; color: var(--secondary-text-color); }
        .options { display: flex; flex-wrap: wrap; gap: 8px; }
        .option { flex: 1 0 auto; min-height: 44px; padding: 9px 12px; border: 1px solid var(--divider-color); border-radius: 12px; background: transparent; font-size: 13px; display: flex; align-items: center; justify-content: center; gap: 5px; transition: background .15s ease, transform .15s ease; }
        .option.selected { background: var(--primary-color); border-color: var(--primary-color); color: var(--text-primary-color, white); }
        .option ha-icon { --mdc-icon-size: 18px; }
        .apply { width: 100%; margin-top: 22px; min-height: 50px; background: var(--primary-color); color: var(--text-primary-color, white); border: none; border-radius: 14px; font-weight: 600; font-size: 16px; letter-spacing: 3px; }
        .feedback { min-height: 24px; margin: 12px 0 0; text-align: center; font-size: 12px; color: var(--secondary-text-color); overflow-wrap: anywhere; }
        .feedback.error { color: var(--error-color, #db4437); }
        .notice { margin: 0 0 16px; font-size: 13px; color: var(--error-color, #db4437); }
        @media (max-width: 360px) { .remote { padding: 18px 14px; } .option { padding: 9px; } }
        @media (prefers-reduced-motion: reduce) { .option { transition: none; } }
      </style>
      <ha-card><div class="remote">
        <header><div><div class="eyebrow">松下 · 智能空调</div><h2>${escapeHtml(this._config.name)}</h2>
          <div class="room">当前室温 ${numeric(attributes.current_temperature) ? escapeHtml(attributes.current_temperature) + " °C" : "暂无读数"}</div>
        </div><button type="button" class="power ${this._draft.turn_on ? "selected" : ""}" data-action="power" data-control="power"
          aria-label="电源" aria-pressed="${Boolean(this._draft.turn_on)}" ${disabled ? "disabled" : ""}><ha-icon icon="mdi:power"></ha-icon></button></header>
        ${!enabled ? `<p class="notice" role="status">${climate ? "设备暂不可用，请稍后重试。" : "未找到空调实体，请检查 device_id。"}</p>` : ""}
        <div class="display"><div class="display-top"><span>待应用设置</span><span class="status">${this._draft.turn_on === undefined ? "等待设备" : this._draft.turn_on ? "开机" : "关机"}${this._draft.hvac_mode && MODES[this._draft.hvac_mode] ? " · " + MODES[this._draft.hvac_mode][0] : ""}</span></div>
          <div class="temperature">
            <button type="button" class="adjust" data-action="temperature" data-index="-1" data-control="decrease" aria-label="降低设定温度" ${disabled || temperature <= min ? "disabled" : ""}>−</button>
            <div class="value" aria-label="设定温度 ${escapeHtml(temperature ?? "未知")} 摄氏度">${escapeHtml(temperature ?? "—")}<span class="unit">°C</span></div>
            <button type="button" class="adjust" data-action="temperature" data-index="1" data-control="increase" aria-label="升高设定温度" ${disabled || temperature >= max ? "disabled" : ""}>+</button>
          </div><div class="temperature-caption">设定温度 · ${escapeHtml(min)}–${escapeHtml(max)} °C</div>
        </div>
        ${this._group("运行模式", "hvac_mode", modes, (value) => MODES[value][0], enabled)}
        ${this._group("风速", "wind_set", attributes.fan_modes || [], (value) => FAN_LABELS[String(value).toLowerCase()] || value, enabled)}
        ${this._group("上下风向", "portrait_wind", portrait?.attributes.options || [], (value) => value, enabled && available(portrait))}
        ${this._group("左右风向", "orientation_wind", orientation?.attributes.options || [], (value) => value, enabled && available(orientation))}
        <button type="button" class="apply" data-action="apply" data-control="apply" ${disabled ? "disabled" : ""}>${this._pending ? "正在应用…" : "应用"}</button>
        <p class="feedback ${this._error && this._message ? "error" : ""}" role="status" aria-live="polite">${escapeHtml(this._message || "先调整，再一次应用所有设置")}</p>
      </div></ha-card>`;
    if (focus) {
      const target = Array.from(this.shadowRoot.querySelectorAll("[data-control]"))
        .find((element) => element.dataset.control === focus);
      if (target && !target.disabled) target.focus({ preventScroll: true });
    }
  }
}

class PanasonicRemoteCardEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
  }

  setConfig(config) {
    this._config = { ...config };
    this.render();
  }

  set hass(hass) {
    this._hass = hass;
    this.render();
  }

  _updateConfig(key, value) {
    this._config = { ...this._config, [key]: value };
    this.dispatchEvent(new CustomEvent("config-changed", {
      detail: { config: { ...this._config } },
      bubbles: true,
      composed: true,
    }));
  }

  render() {
    if (!this._config) return;
    if (!this.shadowRoot.querySelector("select")) {
      this.shadowRoot.innerHTML = `
        <style>
          :host { display: block; color: var(--primary-text-color); }
          * { box-sizing: border-box; }
          .fields { display: grid; gap: 20px; padding: 8px 0; }
          label { display: grid; gap: 8px; font-size: 14px; }
          select, input { width: 100%; min-width: 0; min-height: 48px; padding: 12px;
            font: inherit; color: var(--primary-text-color); border: 1px solid var(--divider-color);
            border-radius: 12px; background: var(--card-background-color); }
          select:focus-visible, input:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
          select:disabled { cursor: not-allowed; }
          .hint { margin: 0; font-size: 13px; line-height: 1.6; color: var(--secondary-text-color); overflow-wrap: anywhere; }
          [hidden] { display: none; }
        </style>
        <div class="fields">
          <label for="device">空调设备
            <select id="device" aria-describedby="device-hint"></select>
          </label>
          <p id="device-hint" class="hint" role="status"></p>
          <label for="name">卡片名称
            <input id="name" type="text" placeholder="空调遥控器">
          </label>
        </div>`;
      this.shadowRoot.querySelector("select").addEventListener("change", (event) => {
        this._updateConfig("device_id", event.target.value);
      });
      this.shadowRoot.querySelector("input").addEventListener("input", (event) => {
        this._updateConfig("name", event.target.value);
      });
    }

    const devices = new Map();
    for (const state of Object.values(this._hass?.states || {})) {
      if (!state.entity_id?.startsWith("climate.") || !state.attributes?.device_id) continue;
      const deviceId = String(state.attributes.device_id);
      if (!devices.has(deviceId)) {
        devices.set(deviceId, state.attributes.friendly_name || deviceId);
      }
    }
    const current = this._config.device_id || "";
    const options = ['<option value="" disabled>请选择空调设备</option>'];
    if (current && !devices.has(current)) {
      options.push(`<option value="${escapeHtml(current)}">（当前值：${escapeHtml(current)}）</option>`);
    }
    for (const [deviceId, label] of devices) {
      options.push(`<option value="${escapeHtml(deviceId)}">${escapeHtml(label)}</option>`);
    }
    const select = this.shadowRoot.querySelector("select");
    const markup = options.join("");
    if (this._optionsMarkup !== markup) {
      select.innerHTML = markup;
      this._optionsMarkup = markup;
    }
    select.value = current;
    select.disabled = !devices.size && !current;
    const hint = this.shadowRoot.querySelector(".hint");
    hint.textContent = devices.size ? "" : "暂无可选空调设备，请确认已添加集成且空调实体已加载。";
    hint.hidden = Boolean(devices.size);
    const name = this.shadowRoot.querySelector("input");
    const value = this._config.name ?? "";
    if (name.value !== value) name.value = value;
  }
}

if (!customElements.get("panasonic-remote-card-editor")) {
  customElements.define("panasonic-remote-card-editor", PanasonicRemoteCardEditor);
}
if (!customElements.get("panasonic-remote-card")) {
  customElements.define("panasonic-remote-card", PanasonicRemoteCard);
}
window.customCards = window.customCards || [];
const cardMetadata = {
  type: "panasonic-remote-card",
  name: "松下空调遥控器",
  description: "像使用遥控器一样调整温度、模式、风速与风向，最后一次应用。",
  preview: true,
};
window.customCards["panasonic-remote-card"] = cardMetadata;
if (Array.isArray(window.customCards) && !window.customCards.some((card) => card.type === cardMetadata.type)) {
  window.customCards.push(cardMetadata);
}
