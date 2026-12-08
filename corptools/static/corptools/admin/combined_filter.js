(() => {
    "use strict";

    const translate = window.gettext || ((message) => message);

    function newGroup() {
        return { operator: "and", children: [] };
    }

    function startEditor(widget) {
        const input = widget.querySelector("textarea");
        const editor = widget.querySelector("[data-filter-editor]");
        const options = widget.querySelector("[data-filter-options]");
        let expression;

        try {
            expression = JSON.parse(input.value || "null") || newGroup();
            editor.append(renderGroup(expression));
        } catch {
            return;
        }

        input.hidden = true;
        input.required = false;
        editor.hidden = false;
        saveExpression();

        function saveExpression() {
            input.value = JSON.stringify(expression);
        }

        function action(label, handler) {
            const button = document.createElement("button");
            button.type = "button";
            button.textContent = translate(label);
            button.addEventListener("click", handler);
            return button;
        }

        function renderGroup(group, removeButton) {
            const box = document.createElement("div");
            box.className = "ct-filter-group";
            const controls = document.createElement("div");
            controls.className = "ct-filter-controls";
            const operator = document.createElement("select");
            operator.setAttribute("aria-label", translate("Group operator"));
            operator.add(new Option(translate("All of (AND)"), "and"));
            operator.add(new Option(translate("Any of (OR)"), "or"));
            operator.value = group.operator;
            operator.addEventListener("change", () => {
                group.operator = operator.value;
                saveExpression();
            });
            controls.append(operator);
            if (removeButton) {
                controls.append(removeButton);
            }

            const entries = document.createElement("div");
            const actions = document.createElement("div");
            actions.className = "ct-filter-controls";
            actions.append(
                action("Add filter", () => append({ filter: null })),
                action("Add group", () => append(newGroup())),
            );
            box.append(controls, entries, actions);
            group.children.forEach(renderEntry);
            return box;

            function append(entry) {
                group.children.push(entry);
                const row = renderEntry(entry);
                saveExpression();
                row.querySelector("select").focus();
            }

            function renderEntry(entry) {
                const row = document.createElement("div");
                const isFilter = Object.hasOwn(entry, "filter");
                const remove = action(isFilter ? "Remove filter" : "Remove group", () => {
                    group.children.splice(group.children.indexOf(entry), 1);
                    row.remove();
                    saveExpression();
                    operator.focus();
                });
                if (isFilter) {
                    row.className = "ct-filter-controls";
                    const select = options.content.firstElementChild.cloneNode(true);
                    select.value = entry.filter ?? "";
                    if (entry.filter && select.selectedIndex < 0) {
                        select.add(new Option(translate("Unavailable smart filter") + " #" + entry.filter, entry.filter));
                        select.value = entry.filter;
                    }
                    select.addEventListener("change", () => {
                        entry.filter = select.value ? Number(select.value) : null;
                        saveExpression();
                    });
                    row.append(select, remove);
                } else {
                    row.append(renderGroup(entry, remove));
                }
                entries.append(row);
                return row;
            }
        }
    }

    document.addEventListener("DOMContentLoaded", () => {
        document.querySelectorAll("[data-combined-filter]").forEach(startEditor);
    });
})();
