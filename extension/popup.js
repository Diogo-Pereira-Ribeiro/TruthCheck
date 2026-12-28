
const API_URL = "http://localhost:8001";
const SITE_URL = "http://localhost:3000";

const analyzeButton = document.getElementById("analyze");
const detailsButton = document.getElementById("details");
const openSiteButton = document.getElementById("open-site");
const scoreElement = document.getElementById("score");
const statusElement = document.getElementById("status");

let currentAnalysisId = null;
let activeTabId = null;
let polling = false;

analyzeButton.addEventListener("click", analyzePage);

openSiteButton.addEventListener("click", () => {
    chrome.tabs.create({ url: SITE_URL });
});

detailsButton.addEventListener("click", () => {
    if (!currentAnalysisId) return;

    chrome.tabs.create({
        url: `${SITE_URL}/?analysis_id=${currentAnalysisId}`
    });
});

async function initialize() {
    const [tab] = await chrome.tabs.query({
        active: true,
        currentWindow: true
    });

    if (!tab || tab.id === undefined) return;

    activeTabId = tab.id;

    const saved = await chrome.storage.session.get(
        `analysis_${activeTabId}`
    );

    const analysis = saved[`analysis_${activeTabId}`];

    if (!analysis) return;

    currentAnalysisId = analysis.analysisId;

    if (analysis.status === "completed") {
        displayResult(analysis);
    } else {
        statusElement.textContent = "A análise continua em processamento...";
        detailsButton.style.display = "none";
        pollAnalysis(currentAnalysisId);
    }
}

async function analyzePage() {
    if (polling) return;

    try {
        analyzeButton.disabled = true;
        detailsButton.style.display = "none";

        scoreElement.textContent = "--/100";
        statusElement.textContent = "A recolher dados da página...";

        const [tab] = await chrome.tabs.query({
            active: true,
            currentWindow: true
        });

        if (!tab || tab.id === undefined) {
            throw new Error("Não foi possível identificar a página.");
        }

        activeTabId = tab.id;

        const results = await chrome.scripting.executeScript({
            target: { tabId: activeTabId },
            func: () => ({
                title: document.title,
                content: document.body.innerText,
                url: window.location.href,
                language: document.documentElement.lang
            })
        });

        const page = results[0].result;

        if (!page.title || !page.content || page.content.trim().length < 20) {
            throw new Error("Não foi possível obter texto suficiente.");
        }

        statusElement.textContent = "A enviar notícia para análise...";

        const response = await fetch(`${API_URL}/api/analyses`, {
            method: "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify({
                title: page.title.slice(0, 500),
                content: page.content.trim().slice(0, 30000),
                url: page.url,
                language: page.language.toLowerCase().startsWith("en")
                    ? "en"
                    : "pt"
            })
        });

        if (!response.ok) {
            throw new Error("Erro ao enviar a notícia para o backend.");
        }

        const data = await response.json();

        currentAnalysisId = data.analysis_id;

        await saveAnalysis({
            analysisId: currentAnalysisId,
            status: "processing",
            score: null,
            pageUrl: page.url
        });

        statusElement.textContent = "A analisar notícia...";

        await pollAnalysis(currentAnalysisId);

    } catch (error) {
        statusElement.textContent = error.message;
    } finally {
        analyzeButton.disabled = false;
    }
}

async function pollAnalysis(analysisId) {
    if (polling) return;

    polling = true;

    try {
        for (let attempt = 0; attempt < 120; attempt++) {
            await new Promise(resolve => setTimeout(resolve, 3000));

            const response = await fetch(
                `${API_URL}/api/analyses/${analysisId}`
            );

            if (!response.ok) {
                throw new Error("Erro ao consultar o resultado.");
            }

            const data = await response.json();

            if (data.status === "completed") {
                const analysis = {
                    analysisId,
                    status: "completed",
                    score: data.global_score,
                    pageUrl: (await chrome.tabs.get(activeTabId)).url
                };

                await saveAnalysis(analysis);
                displayResult(analysis);
                return;
            }

            if (data.status === "failed") {
                throw new Error("A análise falhou.");
            }

            statusElement.textContent = "A analisar notícia...";
        }

        statusElement.textContent = "A análise continua em processamento.";

    } catch (error) {
        statusElement.textContent = error.message;
    } finally {
        polling = false;
    }
}

async function saveAnalysis(analysis) {
    if (activeTabId === null) return;

    await chrome.storage.session.set({
        [`analysis_${activeTabId}`]: analysis
    });
}

function displayResult(analysis) {
    currentAnalysisId = analysis.analysisId;

    if (analysis.score === null || analysis.score === undefined) {
        scoreElement.textContent = "--/100";
        statusElement.textContent = "Não foi possível calcular uma pontuação.";
    } else {
        scoreElement.textContent = `${analysis.score}/100`;
        statusElement.textContent = "Análise concluída.";
    }

    detailsButton.style.display = "block";
}

initialize();
