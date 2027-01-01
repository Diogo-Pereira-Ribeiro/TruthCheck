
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
        statusElement.textContent = "A identificar a página...";

        const [tab] = await chrome.tabs.query({
            active: true,
            currentWindow: true
        });

        if (!tab || tab.id === undefined || !tab.url) {
            throw new Error("Não foi possível identificar a página.");
        }

        activeTabId = tab.id;

        if (!tab.url.startsWith("http://") && !tab.url.startsWith("https://")) {
            throw new Error("Esta página não permite análise.");
        }

        statusElement.textContent = "A enviar URL para análise...";

        const response = await fetch(`${API_URL}/api/analyses`, {
            method: "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify({
                url: tab.url,
                language: "pt"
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
            pageUrl: tab.url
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

    const finishedStatuses = [
        "completed",
        "failed",
        "inconclusive",
        "not_applicable"
    ];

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

            if (finishedStatuses.includes(data.status)) {
                const analysis = {
                    analysisId,
                    status: data.status,
                    score: data.global_score,
                    pageUrl: (await chrome.tabs.get(activeTabId)).url
                };

                await saveAnalysis(analysis);
                displayResult(analysis);
                return;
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

    if (analysis.status === "inconclusive") {
        scoreElement.textContent = "Inconclusiva";
        statusElement.textContent = "Não foi possível determinar a fiabilidade da notícia.";
    } else if (analysis.status === "failed") {
        scoreElement.textContent = "Falhou";
        statusElement.textContent = "Ocorreu um erro durante a análise.";
    } else if (
        analysis.score === null ||
        analysis.score === undefined
    ) {
        scoreElement.textContent = "N/A";
        statusElement.textContent = "Não existe pontuação disponível.";
    } else {
        scoreElement.textContent = `${analysis.score}/100`;
        statusElement.textContent = "Análise concluída.";
    }

    detailsButton.style.display = "block";
}


initialize();
