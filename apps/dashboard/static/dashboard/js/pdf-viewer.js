// Shows the PDF of a lesson as pictures of its pages. There is no save or print
// button, and it works on phones, where a browser cannot show a PDF inside a page.
const ZOOMS = [0.5, 0.75, 1, 1.25, 1.5, 2, 3];

document.querySelectorAll('.app-pdf').forEach(show);

async function show(box) {
    const status = box.querySelector('[data-pdf-status]');
    const pagesBox = box.querySelector('[data-pdf-pages]');

    let pdf;
    let firstPage;
    try {
        const pdfjs = await import(box.dataset.lib);
        pdfjs.GlobalWorkerOptions.workerSrc = box.dataset.worker;
        pdf = await pdfjs.getDocument({ url: box.dataset.pdf }).promise;
        firstPage = await pdf.getPage(1);
    } catch {
        status.textContent = 'This file could not be opened. Reload the page to try again.';
        return;
    }

    // One empty frame per page, in the shape of the first page. A page is drawn
    // when it comes near the screen and cleared when it is far away, so a long
    // PDF does not fill the memory of a phone.
    const shape = firstPage.getViewport({ scale: 1 });
    const pages = [];
    for (let number = 1; number <= pdf.numPages; number++) {
        const frame = document.createElement('div');
        frame.className = 'app-pdf-page';
        frame.style.aspectRatio = `${shape.width} / ${shape.height}`;
        const canvas = document.createElement('canvas');
        canvas.setAttribute('role', 'img');
        canvas.setAttribute('aria-label', `Page ${number}`);
        frame.append(canvas);
        pagesBox.append(frame);
        pages.push({ number, frame, canvas, near: false, width: 0, turn: 0, task: null });
    }

    const draw = async (page) => {
        const width = page.frame.clientWidth;
        if (!width || page.width === width) return;
        page.width = width;
        const turn = ++page.turn;

        const source = await pdf.getPage(page.number);
        if (page.task) {
            // One canvas can hold one drawing at a time: wait until the old one has stopped.
            page.task.cancel();
            try { await page.task.promise; } catch { /* stopped, as asked */ }
        }
        if (turn !== page.turn) return; // a newer drawing of this page has started

        const base = source.getViewport({ scale: 1 });
        page.frame.style.aspectRatio = `${base.width} / ${base.height}`;
        const sharp = Math.min(window.devicePixelRatio || 1, 2);
        const viewport = source.getViewport({ scale: (width / base.width) * sharp });
        page.canvas.width = viewport.width;
        page.canvas.height = viewport.height;
        page.task = source.render({ canvasContext: page.canvas.getContext('2d'), viewport });
        try { await page.task.promise; } catch { /* stopped by a newer drawing */ }
    };

    const clear = (page) => {
        page.turn++;
        page.width = 0;
        if (page.task) page.task.cancel();
        page.canvas.width = page.canvas.height = 0;
    };

    const drawNear = () => pages.filter((page) => page.near).forEach(draw);

    const watcher = new IntersectionObserver((entries) => {
        for (const entry of entries) {
            const page = pages[entry.target.dataset.index];
            page.near = entry.isIntersecting;
            if (page.near) draw(page); else clear(page);
        }
    }, { root: pagesBox, rootMargin: '150% 0px' });
    pages.forEach((page, index) => {
        page.frame.dataset.index = index;
        watcher.observe(page.frame);
    });

    // The box changes its width when the phone is turned or full screen starts.
    let waiting;
    new ResizeObserver(() => {
        clearTimeout(waiting);
        waiting = setTimeout(drawNear, 150);
    }).observe(pagesBox);

    const showPageNumber = () => {
        const top = pagesBox.scrollTop + pagesBox.clientHeight / 3;
        const current = pages.find((page) => page.frame.offsetTop + page.frame.offsetHeight > top) || pages[pages.length - 1];
        status.textContent = `Page ${current.number} of ${pdf.numPages}`;
    };
    pagesBox.addEventListener('scroll', () => requestAnimationFrame(showPageNumber), { passive: true });
    showPageNumber();

    let zoom = 1;
    box.querySelectorAll('[data-pdf-zoom]').forEach((button) => {
        button.addEventListener('click', () => {
            const next = ZOOMS[ZOOMS.indexOf(zoom) + Number(button.dataset.pdfZoom)];
            if (!next) return;
            zoom = next;
            pagesBox.style.setProperty('--zoom', zoom);
            requestAnimationFrame(drawNear);
        });
    });

    const fullButton = box.querySelector('[data-pdf-full]');
    if (box.requestFullscreen) {
        fullButton.hidden = false;
        fullButton.addEventListener('click', () => {
            if (document.fullscreenElement) document.exitFullscreen(); else box.requestFullscreen();
        });
    }

    // Without "Allow download", a page cannot be saved as a picture from the right-click menu.
    if ('protect' in box.dataset) pagesBox.addEventListener('contextmenu', (event) => event.preventDefault());
}
