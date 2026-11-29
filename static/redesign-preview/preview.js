/*
 * Minimal renderer for the pysal.org redesign preview pages.
 *
 * Each page holds its markup in <script type="text/x-template" id="dc-template">
 * and defines `class Component extends DCLogic` with a renderVals() method.
 * Supported template syntax:
 *   {{ path.to.value }}                 text or attribute hole (dotted lookup)
 *   onClick="{{ fn }}" / onChange=...   event handlers returned by renderVals()
 *   <sc-for list="{{ xs }}" as="x">     repeat, with x and $index in scope
 *   <sc-if value="{{ cond }}">          conditional block
 */
(function () {
  "use strict";

  function resolve(path, scope) {
    path = path.trim();
    if (path === "true") return true;
    if (path === "false") return false;
    if (/^-?\d+(\.\d+)?$/.test(path)) return Number(path);
    return path.split(".").reduce(function (o, k) {
      return o == null ? undefined : o[k];
    }, scope);
  }

  function esc(v) {
    if (v == null) return "";
    return String(v)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function holeVal(s, scope) {
    var m = /^\s*\{\{\s*(.+?)\s*\}\}\s*$/.exec(s || "");
    return m ? resolve(m[1], scope) : s;
  }

  function parseAttrs(s) {
    var out = {}, re = /([\w-]+)="([^"]*)"/g, m;
    while ((m = re.exec(s))) out[m[1]] = m[2];
    return out;
  }

  function interp(str, scope, handlers) {
    str = str.replace(/\s(on[A-Z]\w*)="\{\{\s*([\w.$]+)\s*\}\}"/g, function (_, name, path) {
      var fn = resolve(path, scope);
      if (typeof fn !== "function") return "";
      handlers.push(fn);
      return ' data-dc-on="' + name.slice(2).toLowerCase() + ":" + (handlers.length - 1) + '"';
    });
    return str.replace(/\{\{\s*([^}]+?)\s*\}\}/g, function (_, p) {
      return esc(resolve(p, scope));
    });
  }

  function renderTpl(tpl, scope, handlers) {
    var out = "", i = 0, open = /<sc-(for|if)\b([^>]*)>/g;
    for (;;) {
      open.lastIndex = i;
      var m = open.exec(tpl);
      if (!m) { out += interp(tpl.slice(i), scope, handlers); break; }
      out += interp(tpl.slice(i, m.index), scope, handlers);
      var tag = "sc-" + m[1];
      var pair = new RegExp("<" + tag + "\\b[^>]*>|</" + tag + ">", "g");
      pair.lastIndex = open.lastIndex;
      var depth = 1, mm;
      while (depth > 0) {
        mm = pair.exec(tpl);
        if (!mm) throw new Error("unclosed <" + tag + ">");
        depth += mm[0].charAt(1) === "/" ? -1 : 1;
      }
      var inner = tpl.slice(open.lastIndex, mm.index);
      i = pair.lastIndex;
      var attrs = parseAttrs(m[2]);
      if (m[1] === "for") {
        var list = holeVal(attrs.list, scope) || [];
        var as = attrs.as || "item";
        for (var k = 0; k < list.length; k++) {
          var s = Object.assign({}, scope);
          s[as] = list[k];
          s.$index = k;
          out += renderTpl(inner, s, handlers);
        }
      } else if (holeVal(attrs.value, scope)) {
        out += renderTpl(inner, scope, handlers);
      }
    }
    return out;
  }

  var root, template, component;

  function render() {
    var handlers = [];
    var html = renderTpl(template, component.renderVals(), handlers);

    // keep focus and caret in a text field across re-renders
    var fields = root.querySelectorAll("input, select, textarea");
    var active = Array.prototype.indexOf.call(fields, document.activeElement);
    var caret = active >= 0 && "selectionStart" in fields[active] ? fields[active].selectionStart : null;

    root.innerHTML = html;

    root.querySelectorAll("[data-dc-on]").forEach(function (el) {
      var parts = el.getAttribute("data-dc-on").split(":");
      var type = parts[0];
      if (type === "change" && el.tagName !== "SELECT") type = "input";
      el.addEventListener(type, handlers[+parts[1]]);
    });
    root.querySelectorAll("select[value]").forEach(function (el) {
      el.value = el.getAttribute("value");
    });
    if (active >= 0) {
      var f = root.querySelectorAll("input, select, textarea")[active];
      if (f) {
        f.focus();
        if (caret != null && f.setSelectionRange) {
          try { f.setSelectionRange(caret, caret); } catch (e) {}
        }
      }
    }
  }

  window.DCLogic = function DCLogic(props) {
    this.props = props || {};
    this.state = {};
  };
  window.DCLogic.prototype.setState = function (patch) {
    Object.assign(this.state, typeof patch === "function" ? patch(this.state) : patch);
    render();
  };
  window.DCLogic.prototype.forceUpdate = render;

  window.dcMount = function (Component) {
    root = document.getElementById("dc-root");
    template = document.getElementById("dc-template").textContent;
    component = new Component({});
    render();
    if (component.componentDidMount) component.componentDidMount();
  };

  // exposed for tests
  window.dcRenderTemplate = renderTpl;
})();
