
chrome.tabs.onUpdated.addListener(async (tabId, changeInfo) => {
    if (!changeInfo.url) return;

    const key = `analysis_${tabId}`;

    const saved = await chrome.storage.session.get(key);
    const analysis = saved[key];

    if (analysis && analysis.pageUrl !== changeInfo.url) {
        await chrome.storage.session.remove(key);
    }
});
