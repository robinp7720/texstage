// SPDX-FileCopyrightText: 2026 Stefan Decker
// SPDX-License-Identifier: Apache-2.0
// Each answer card can be dragged. The arrow buttons beside it move it one place at a time.
export function bindOrder(list, send, onChange) {
  let drag = null;

  function save() {
    const rows = [...list.children];
    for (const row of rows) {
      row.querySelector('[data-dir="-1"]').disabled = !row.previousElementSibling;
      row.querySelector('[data-dir="1"]').disabled = !row.nextElementSibling;
    }
    onChange(rows.map((row) => row.dataset.id));
  }
  save();

  list.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-dir]");
    if (!button || button.disabled || send.disabled) return;
    const row = button.closest(".item");
    if (button.dataset.dir === "-1") row.previousElementSibling.before(row);
    else row.nextElementSibling.after(row);
    save();
    (button.disabled ? row.querySelector("button:enabled") : button).focus();
  });

  function place(y) {
    const { row, card, offset } = drag;
    const before = [...list.children].find((other) => {
      if (other === row) return false;
      const box = other.getBoundingClientRect();
      return y < box.top + box.height / 2;
    }) || null;
    if (row.nextElementSibling !== before) list.insertBefore(row, before);
    // The row holds its new place while the card follows the finger.
    card.style.transform = `translateY(${y - offset - row.getBoundingClientRect().top}px)`;
  }

  function scrollAtEdge() {
    drag.frame = 0;
    const { top, bottom } = list.getBoundingClientRect();
    const up = drag.y < 48 && top < 0;
    const down = drag.y > innerHeight - 48 && bottom > innerHeight;
    if (!up && !down) return;
    window.scrollBy(0, up ? -8 : 8);
    place(drag.y);
    drag.frame = requestAnimationFrame(scrollAtEdge);
  }

  list.addEventListener("pointerdown", (event) => {
    const card = event.target.closest(".answer");
    if (!card || send.disabled || !event.isPrimary || event.button !== 0) return;
    const row = card.closest(".item");
    // Capture on the list, which stays in the document as the row changes places.
    list.setPointerCapture(event.pointerId);
    event.preventDefault();
    drag = { id: event.pointerId, row, card, next: row.nextElementSibling,
      offset: event.clientY - row.getBoundingClientRect().top, y: event.clientY, frame: 0 };
    row.classList.add("dragging");
    send.disabled = true;
  });

  list.addEventListener("pointermove", (event) => {
    if (event.pointerId !== drag?.id) return;
    drag.y = event.clientY;
    place(drag.y);
    if (!drag.frame) drag.frame = requestAnimationFrame(scrollAtEdge);
  });

  // A fast touch drag can start a native fling that consumes the next tap on an arrow or Submit.
  list.addEventListener("touchmove", (event) => {
    if (drag && event.cancelable) event.preventDefault();
  }, { passive: false });

  function finish(event) {
    if (event.pointerId !== drag?.id) return;
    const { row, card, next, frame } = drag;
    cancelAnimationFrame(frame);
    if (event.type === "pointerup") place(event.clientY);
    else if (row.nextElementSibling !== next) list.insertBefore(row, next);
    row.classList.remove("dragging");
    card.style.removeProperty("transform");
    drag = null;
    send.disabled = false;
    save();
  }
  list.addEventListener("pointerup", finish);
  list.addEventListener("pointercancel", finish);
  list.addEventListener("lostpointercapture", (event) => {
    if (event.target === list) finish(event);
  });
}
