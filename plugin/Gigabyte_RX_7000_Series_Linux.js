// SPDX-License-Identifier: GPL-2.0-or-later
// Gigabyte Radeon RX 7000 RGB for SignalRGB on Linux.
//
// SignalRGB for Linux does not give plugins access to a graphics card's I2C bus,
// so this plugin does not talk to the card itself. It finds the small helper
// "amdgpu-rgbd" on localhost, which does the I2C part, and sends it colors.
// Install both with install.sh. See README.md.
export function Name() { return "Gigabyte Radeon RX 7000 Series (Linux)"; }
export function Version() { return "0.1.0"; }
export function Type() { return "network"; }
export function Publisher() { return "Community"; }
export function Size() { return [5, 3]; }
export function DefaultPosition() { return [120, 80]; }
export function DefaultScale() { return 8.0; }
export function LedNames() { return ["Top left", "Center", "Top right", "Bottom left", "Bottom right"]; }
export function LedPositions() { return zonePositions; }
export function ImageUrl() { return "https://assets.signalrgb.com/devices/brands/gigabyte/gpus/gpu.png"; }

export function ControllableParameters() {
    return [
        {property: "gpuEffect", group: "lighting", label: "Lighting Mode", type: "combobox",
         values: ["Canvas", "Rainbow Cycle", "Breathing", "Wave"], default: "Canvas"},
        {property: "gpuZones", group: "lighting", label: "Canvas Zone Mapping", type: "combobox",
         values: ["Blended", "Split", "2D Zones"], default: "Blended"},
        {property: "gpuSpeed", group: "lighting", label: "Hardware Animation Speed", type: "combobox",
         values: ["Slow", "Medium", "Fast"], default: "Medium"},
        {property: "gpuTint", group: "lighting", label: "Breathing / Wave Color", type: "color",
         min: "0", max: "360", default: "#009bde"},
    ];
}

const zonePositions = [[0, 0], [2, 1], [4, 0], [0, 2], [4, 2]];

// Wire protocol to amdgpu-rgbd (UDP, localhost). Keep in sync with daemon/amdgpu_rgbd.py.
const MAGIC = 0xA5;
const PROTO = 1;
const CMD_STATIC = 1;
const CMD_EFFECT = 2;
const CMD_OFF = 3;
const MODE_BREATHING = 2;
const MODE_RAINBOW = 3;
const MODE_WAVE = 7;
const RESEND_MS = 1000;   // the helper may have restarted; tell it the state again

let lastKey = "";
let lastSentAt = 0;

export function Initialize() {
    device.setName(controller.name);
    device.addFeature("udp");
    lastKey = "";
    lastSentAt = 0;
}

function send(cmd, payload) {
    udp.send(controller.ip, controller.port, [MAGIC, PROTO, cmd, controller.gpu].concat(payload));
}

function canvasColor(x, y) {
    const c = device.color(x, y);
    return [c[0], c[1], c[2]];
}

function hexToRgb(hex) {
    const n = parseInt(hex.slice(1), 16);
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

function zoneColors() {
    const mapping = typeof gpuZones === "undefined" ? "Blended" : gpuZones;
    if (mapping === "2D Zones") {
        return zonePositions.map(function (p) { return canvasColor(p[0], p[1]); });
    }
    const left = canvasColor(0, 0);
    const right = canvasColor(4, 0);
    if (mapping === "Split") {
        return [left, right, right, left, right];
    }
    const mix = [0, 1, 2].map(function (i) { return Math.round((left[i] + right[i]) / 2); });
    return [mix, mix, mix, mix, mix];
}

export function Render() {
    let cmd = CMD_STATIC;
    let payload = [];
    if (gpuEffect === "Canvas") {
        zoneColors().forEach(function (c) { payload = payload.concat(c); });
    } else {
        cmd = CMD_EFFECT;
        const mode = gpuEffect === "Rainbow Cycle" ? MODE_RAINBOW : gpuEffect === "Breathing" ? MODE_BREATHING : MODE_WAVE;
        const speed = gpuSpeed === "Fast" ? 5 : gpuSpeed === "Slow" ? 0 : 2;
        const tint = mode === MODE_RAINBOW ? [0, 0, 0] : hexToRgb(gpuTint);
        payload = [mode, speed].concat(tint);
    }
    const key = cmd + ":" + payload.join(",");
    const now = Date.now();
    if (key === lastKey && now - lastSentAt < RESEND_MS) {
        return;
    }
    lastKey = key;
    lastSentAt = now;
    send(cmd, payload);
}

export function Shutdown() {
    send(CMD_OFF, []);
}

export function DiscoveryService() {
    this.IconUrl = "https://assets.signalrgb.com/devices/brands/gigabyte/gpus/gpu.png";
    // The helper listens on UDP 47890 of the local machine and answers this request.
    this.UdpBroadcastPort = 47890;
    this.UdpListenPort = 47891;
    this.UdpBroadcastAddress = "127.0.0.1";
    this.tick = 0;

    this.Initialize = function () {};

    this.Update = function () {
        if (this.tick++ % 5 === 0) {
            service.broadcast("AMDGPU-RGB-DISCOVER");
        }
    };

    this.Discovered = function (value) {
        let reply;
        try {
            reply = JSON.parse(responseText(value.response));
        } catch (e) {
            // service.log is not visible in SignalRGB's log file, so tell the helper.
            service.broadcast("AMDGPU-RGB-DEBUG unreadable reply (" + typeof value.response + "): " + e + " :: " + String(value.response).slice(0, 80));
            return;
        }
        if (reply.service !== "amdgpu-rgbd" || reply.proto !== 1) {
            return;
        }
        const existing = service.getController(reply.id);
        if (existing === undefined) {
            const cont = new GpuController(reply, value);
            service.addController(cont);
            service.announceController(cont);
        } else {
            existing.ip = value.ip;
            existing.port = value.port;
        }
    };
}

// SignalRGB hands the reply over as text, or as something that converts to text.
function responseText(raw) {
    let text = typeof raw === "string" ? raw : String(raw);
    if (text.charAt(0) !== "{" && /^[\d,\s]+$/.test(text)) {
        text = String.fromCharCode.apply(null, text.split(",").map(Number));
    }
    return text;
}

class GpuController {
    constructor(reply, value) {
        this.id = reply.id;
        this.name = reply.name;
        this.gpu = reply.gpu;
        this.ip = value.ip;
        this.port = value.port;
    }
    update() {}
}
