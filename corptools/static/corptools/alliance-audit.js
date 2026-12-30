(() => {
    const toolbar = document.getElementById("roster-filters");
    const body = document.querySelector("#alliance-roster tbody");
    const rows = Array.from(body.rows);
    const search = document.getElementById("roster-search");
    const sort = document.getElementById("roster-sort");
    const buttons = toolbar.querySelectorAll("[data-filter]");
    const count = document.getElementById("roster-count");
    const empty = document.getElementById("roster-empty");
    const compare = {
        name: (a, b) => a.dataset.name.localeCompare(b.dataset.name),
        failing: (a, b) => b.dataset.failures - a.dataset.failures,
        coverage: (a, b) => a.dataset.coverage - b.dataset.coverage,
    };

    function filterRows() {
        const filter = toolbar.querySelector('[aria-pressed="true"]').dataset.filter;
        const term = search.value.trim().toLocaleLowerCase();
        let visible = 0;
        for (const row of rows) {
            const matches = filter === "all" || Object.hasOwn(row.dataset, filter);
            row.hidden = !matches || !row.dataset.name.toLocaleLowerCase().includes(term);
            if (!row.hidden) visible++;
        }
        count.textContent = visible.toLocaleString();
        empty.hidden = visible !== 0;
    }

    function sortRows() {
        const ordered = sort.value === "priority" ? rows : [...rows].sort(compare[sort.value]);
        body.replaceChildren(...ordered);
    }

    for (const button of buttons) {
        button.addEventListener("click", () => {
            for (const item of buttons) item.setAttribute("aria-pressed", item === button);
            filterRows();
        });
    }
    search.addEventListener("input", filterRows);
    sort.addEventListener("change", sortRows);
    sortRows();
    filterRows();
    toolbar.hidden = false;
})();
