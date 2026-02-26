const API_URL = 'http://localhost:8000/api/posts';
const feedContainer = document.getElementById('feed-container');
const postInput = document.getElementById('post-input');
const postBtn = document.getElementById('post-btn');
const postTemplate = document.getElementById('post-template');
const liveStatus = document.getElementById('live-status');
const postCountEl = document.getElementById('post-count');

let renderedPosts = new Set();
let allPosts = [];
let activeFilter = 'all';
let isPolling = false;

lucide.createIcons();

// Filter chip logic
document.querySelectorAll('.chip').forEach(chip => {
    chip.addEventListener('click', () => {
        document.querySelectorAll('.chip').forEach(c => c.classList.remove('active'));
        chip.classList.add('active');
        activeFilter = chip.dataset.filter;
        rerenderFeed();
    });
});

// Initial load + polling
fetchPosts();
startPolling();

postBtn.addEventListener('click', async () => {
    const content = postInput.value.trim();
    if (!content) return;

    postInput.value = '';
    postBtn.disabled = true;
    postBtn.innerHTML = '<div class="spinner"></div> Sending...';

    try {
        const response = await fetch(API_URL, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ content, username: "You" })
        });
        if (response.ok) {
            const data = await response.json();
            allPosts.unshift(data);
            renderPost(data, true);
            updateStatusBar();
        }
    } catch (error) {
        console.error('Error creating post:', error);
    } finally {
        postBtn.disabled = false;
        postBtn.innerHTML = '<i data-lucide="send"></i> Post';
        lucide.createIcons();
    }
});

async function fetchPosts() {
    try {
        const response = await fetch(API_URL);
        if (response.ok) {
            const posts = await response.json();
            updateFeed(posts);
        }
    } catch (error) {
        console.error('Error fetching posts:', error);
    }
}

function updateFeed(posts) {
    allPosts = posts;  // keep full list
    posts.forEach(post => {
        const existingNode = document.getElementById(`post-${post.id}`);
        if (existingNode) {
            updateBotReply(existingNode, post);
        } else {
            renderPost(post, false);
        }
    });
    updateStatusBar();
}

function rerenderFeed() {
    // Re-show/hide cards based on current filter
    document.querySelectorAll('.post-card').forEach(card => {
        const source = card.dataset.source || 'manual';
        if (activeFilter === 'all' || source === activeFilter) {
            card.style.display = '';
        } else {
            card.style.display = 'none';
        }
    });
}

function renderPost(post, prepend = false) {
    if (renderedPosts.has(post.id)) return;
    renderedPosts.add(post.id);

    const clone = postTemplate.content.cloneNode(true);
    const postCard = clone.querySelector('.post-card');
    postCard.id = `post-${post.id}`;
    postCard.dataset.source = post.source || 'manual';

    // Avatar gradient based on source
    const avatar = postCard.querySelector('.avatar');
    if (post.source === 'rss') {
        avatar.style.background = 'linear-gradient(135deg, #0ea5e9, #06b6d4)';
    }

    // Username
    postCard.querySelector('.username').textContent = post.username;

    // Timestamp
    const date = new Date(post.timestamp);
    postCard.querySelector('.timestamp').textContent = date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });

    // Source badge
    const badge = postCard.querySelector('.source-badge');
    const source = post.source || 'manual';
    badge.classList.add(`badge-${source}`);
    if (source === 'rss') badge.textContent = `📰 ${post.feed_name || 'News'}`;
    else badge.textContent = '✏️ Manual';

    // Feed/source tag (subreddit slot reused for feed name)
    if (post.feed_name && post.url) {
        const tag = postCard.querySelector('.subreddit-tag');
        tag.textContent = post.feed_name;
        tag.href = post.url;
        tag.classList.remove('hidden');
    }

    // Post content
    postCard.querySelector('.post-content').textContent = post.content;

    // View on Reddit link
    if (post.url) {
        const footer = postCard.querySelector('.post-footer');
        const link = postCard.querySelector('.view-original');
        link.href = post.url;
        footer.classList.remove('hidden');
    }

    // Show Fact-Check button for RSS articles (not yet checked)
    if (source === 'rss' && !post.bot_reply) {
        const fcPrompt = postCard.querySelector('.fact-check-prompt');
        fcPrompt.classList.remove('hidden');
        const fcBtn = fcPrompt.querySelector('.btn-factcheck');
        fcBtn.addEventListener('click', () => triggerFactCheck(post.id, postCard, fcBtn));
    }

    // Insert
    if (prepend) {
        feedContainer.prepend(postCard);
    } else {
        feedContainer.appendChild(postCard);
    }

    lucide.createIcons();

    // Apply current filter immediately
    const inserted = document.getElementById(`post-${post.id}`);
    if (activeFilter !== 'all' && source !== activeFilter) {
        inserted.style.display = 'none';
    }

    updateBotReply(inserted, post);
}

function updateBotReply(postNode, post) {
    if (!postNode) return;

    const loadingElem = postNode.querySelector('.bot-loading');
    const replyContainer = postNode.querySelector('.bot-reply-container');
    const fcPrompt = postNode.querySelector('.fact-check-prompt');

    if (post.bot_reply) {
        // Hide fact-check button and loading spinner
        if (fcPrompt) fcPrompt.classList.add('hidden');
        loadingElem.classList.add('hidden');
        replyContainer.classList.remove('hidden');

        // Setup Manual Override Buttons
        const btns = replyContainer.querySelectorAll('.btn-override');
        btns.forEach(btn => {
            btn.onclick = () => {
                let v = 'unverified';
                if (btn.classList.contains('btn-true')) v = 'true';
                if (btn.classList.contains('btn-false')) v = 'false';
                if (btn.classList.contains('btn-unverified')) v = 'unverified';
                setManualVerdict(post.id, v, postNode);
            };
        });

        const verdictPill = replyContainer.querySelector('.bot-verdict-pill');
        const verdict = post.bot_reply.verdict || 'unverified';
        verdictPill.textContent = verdict.toUpperCase();
        verdictPill.className = 'bot-verdict-pill';
        verdictPill.classList.add(`verdict-${verdict.toLowerCase().replace(/\s+/g, '-')}`);

        replyContainer.querySelector('.bot-summary').textContent = post.bot_reply.summary;

        if (post.bot_reply.sources && post.bot_reply.sources.length > 0) {
            const sourcesContainer = replyContainer.querySelector('.bot-sources');
            const sourcesList = replyContainer.querySelector('.sources-list');
            sourcesList.innerHTML = '';
            post.bot_reply.sources.forEach(source => {
                const li = document.createElement('li');
                const a = document.createElement('a');
                a.href = source.url;
                a.target = '_blank';
                a.textContent = source.title;
                li.appendChild(a);
                sourcesList.appendChild(li);
            });
            sourcesContainer.classList.remove('hidden');
        }
    } else {
        // For manual posts: show loading spinner while bot is thinking
        // For RSS posts: hide loading (they use the Fact-Check button instead)
        if (post.source === 'manual') {
            loadingElem.classList.remove('hidden');
        } else {
            loadingElem.classList.add('hidden');
        }
        replyContainer.classList.add('hidden');
    }
}

function updateStatusBar() {
    const newsCount = allPosts.filter(p => p.source === 'rss').length;
    if (newsCount > 0) {
        liveStatus.textContent = `Monitoring ${newsCount} news articles`;
    } else {
        liveStatus.textContent = `Waiting for news articles...`;
    }
    postCountEl.textContent = `${allPosts.length} post${allPosts.length !== 1 ? 's' : ''}`;
}

function startPolling() {
    if (isPolling) return;
    isPolling = true;
    setInterval(fetchPosts, 3000);
}

async function triggerFactCheck(postId, postCard, btn) {
    // Disable button and show loading state
    btn.disabled = true;
    btn.innerHTML = '<div class="spinner"></div> Checking...';

    try {
        const res = await fetch(`${API_URL}/${postId}/check`, { method: 'POST' });
        if (res.ok) {
            // Show spinner on the card while bot works
            const loadingElem = postCard.querySelector('.bot-loading');
            const fcPrompt = postCard.querySelector('.fact-check-prompt');
            if (fcPrompt) fcPrompt.classList.add('hidden');
            loadingElem.classList.remove('hidden');
        }
    } catch (e) {
        btn.disabled = false;
        btn.innerHTML = '<i data-lucide="search-check"></i> Fact-Check This';
        lucide.createIcons();
        console.error('Fact-check trigger failed:', e);
    }
}

async function setManualVerdict(postId, verdict, postNode) {
    try {
        const res = await fetch(`${API_URL}/${postId}/verdict`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ verdict })
        });
        if (res.ok) {
            const updatedPost = await res.json();
            // Update the UI immediately
            updateBotReply(postNode, updatedPost);

            // Flash effect
            postNode.classList.add('flash-updated');
            setTimeout(() => postNode.classList.remove('flash-updated'), 500);
        }
    } catch (e) {
        console.error('Manual verdict failed:', e);
    }
}
