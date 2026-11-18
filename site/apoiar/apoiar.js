(function () {
  "use strict";

  var messages = {
    brcode: "PIX Copia e Cola copiado!",
    key: "Chave PIX copiada!"
  };
  var failureMessage = "Não foi possível copiar. Selecione e copie manualmente.";
  var timers = new WeakMap();

  function feedbackFor(button) {
    var id = button.getAttribute("aria-describedby");
    return id ? document.getElementById(id) : null;
  }

  function setFeedback(button, feedback, message, state) {
    if (!feedback) return;
    var previous = timers.get(button);
    if (previous) window.clearTimeout(previous);
    feedback.textContent = message;
    feedback.dataset.state = state;
    button.classList.toggle("is-copied", state === "success");
    button.classList.toggle("is-error", state === "error");
    timers.set(
      button,
      window.setTimeout(function () {
        feedback.textContent = "";
        delete feedback.dataset.state;
        button.classList.remove("is-copied", "is-error");
        timers.delete(button);
      }, state === "error" ? 8000 : 5000)
    );
  }

  function selectForManualCopy(source) {
    if (!source) return;
    var range = document.createRange();
    range.selectNodeContents(source);
    var selection = window.getSelection();
    if (!selection) return;
    selection.removeAllRanges();
    selection.addRange(range);
    source.focus({ preventScroll: true });
  }

  function fallbackCopy(text) {
    var helper = document.createElement("textarea");
    helper.className = "clipboard-helper";
    helper.value = text;
    helper.setAttribute("readonly", "");
    document.body.appendChild(helper);
    helper.select();
    var copied = false;
    try {
      copied = document.execCommand("copy");
    } catch (error) {
      copied = false;
    }
    document.body.removeChild(helper);
    return copied;
  }

  function copy(button, source, kind) {
    if (!source) {
      setFeedback(button, feedbackFor(button), failureMessage, "error");
      return;
    }
    var text = source.textContent;
    if (!text) {
      setFeedback(button, feedbackFor(button), failureMessage, "error");
      selectForManualCopy(source);
      return;
    }

    var complete = function (copied) {
      var feedback = feedbackFor(button);
      if (copied) {
        setFeedback(button, feedback, messages[kind], "success");
      } else {
        setFeedback(button, feedback, failureMessage, "error");
        selectForManualCopy(source);
      }
    };

    if (navigator.clipboard && navigator.clipboard.writeText) {
      try {
        Promise.resolve(navigator.clipboard.writeText(text)).then(
          function () {
            complete(true);
          },
          function () {
            complete(fallbackCopy(text));
          }
        );
        return;
      } catch (error) {
        complete(fallbackCopy(text));
        return;
      }
    }
    complete(fallbackCopy(text));
  }

  document.addEventListener("click", function (event) {
    var target = event.target;
    if (!target || !target.closest) return;
    var button = target.closest("button[data-pix-copy]");
    if (!button) return;
    var kind = button.getAttribute("data-pix-copy");
    if (kind !== "brcode" && kind !== "key") return;
    var source = document.getElementById(button.getAttribute("data-pix-source") || "");
    copy(button, source, kind);
  });
})();
