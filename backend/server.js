const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const nodemailer = require('nodemailer');

const rootDir = __dirname;
const port = Number(process.env.PORT || 4175);
const cloudinaryCloudName = process.env.CLOUDINARY_CLOUD_NAME || '';
const cloudinaryApiKey = process.env.CLOUDINARY_API_KEY || '';
const cloudinaryApiSecret = process.env.CLOUDINARY_API_SECRET || '';
const cloudinaryUploadFolder = process.env.CLOUDINARY_UPLOAD_FOLDER || 'uiu-toolkits/question-bank';
const firebaseWebApiKey = process.env.FIREBASE_WEB_API_KEY || 'AIzaSyA028mrZX2RcDewoBTy0vLHOXWAGR61mOk';

// SMTP Configuration for Email Notifications
const smtpHost = process.env.SMTP_HOST || 'smtp.gmail.com';
const smtpPort = Number(process.env.SMTP_PORT || 587);
const smtpUser = process.env.SMTP_USER || ''; 
const smtpPass = process.env.SMTP_PASS || ''; 
const emailFrom = process.env.EMAIL_FROM || 'UIU Toolkits <noreply@uiu-toolkits.com>';

const adminEmails = (process.env.ADMIN_EMAILS || 'hamimasir5@gmail.com,ahamim2510370@bscse.uiu.ac.bd')
    .split(',')
    .map(email => email.trim().toLowerCase())
    .filter(Boolean);
const allowedOrigins = (process.env.ALLOWED_ORIGINS || '*')
    .split(',')
    .map(origin => origin.trim().replace(/\/+$/, ''))
    .filter(Boolean);

const mimeTypes = {
    '.css': 'text/css; charset=utf-8',
    '.png': 'image/png',
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.svg': 'image/svg+xml',
    '.ico': 'image/x-icon',
    '.pdf': 'application/pdf',
    '.json': 'application/json; charset=utf-8'
};

const pageAliases = {
    '/dashboard': '/dashboard.html',
    '/upload': '/upload.html',
    '/courses': '/courses.html',
    '/all-courses': '/courses.html'
};

function sendJson(response, statusCode, payload, requestOrigin = '') {
    const headers = {
        'Content-Type': 'application/json; charset=utf-8',
        'Cache-Control': 'no-store',
        ...getCorsHeaders(requestOrigin)
    };
    response.writeHead(statusCode, headers);
    response.end(JSON.stringify(payload));
}

function getCorsHeaders(requestOrigin = '') {
    const allowAll = allowedOrigins.includes('*');

    if (!allowAll && (!requestOrigin || !allowedOrigins.includes(requestOrigin))) {
        return { Vary: 'Origin' };
    }

    return {
        'Access-Control-Allow-Origin': allowAll ? '*' : requestOrigin,
        'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
        'Access-Control-Allow-Headers': 'Authorization, Content-Type',
        ...(allowAll ? {} : { Vary: 'Origin' })
    };
}

function sendFile(response, filePath) {
    const extension = path.extname(filePath).toLowerCase();
    response.writeHead(200, {
        'Content-Type': mimeTypes[extension] || 'application/octet-stream',
        'Cache-Control': 'no-store'
    });
    fs.createReadStream(filePath).pipe(response);
}

function readJsonBody(request) {
    return new Promise((resolve, reject) => {
        let body = '';

        request.on('data', chunk => {
            body += chunk;
            if (body.length > 1024 * 1024) {
                request.destroy();
                reject(new Error('Request body is too large.'));
            }
        });

        request.on('end', () => {
            try {
                resolve(body ? JSON.parse(body) : {});
            } catch {
                reject(new Error('Invalid JSON request body.'));
            }
        });

        request.on('error', reject);
    });
}

function getBearerToken(request) {
    const header = request.headers.authorization || '';
    const match = header.match(/^Bearer\s+(.+)$/i);
    return match ? match[1] : '';
}

function getRequestOrigin(request) {
    return String(request.headers.origin || '');
}

function normalizeText(value) {
    return String(value || '').trim();
}

function isValidContactEmail(value) {
    return /^[^\s@]+@[^\s@]+\.[^\s@]+$/i.test(normalizeText(value));
}

function isValidAssetType(value) {
    return ['question', 'solution', 'note', 'lab', 'material'].includes(value);
}

function sanitizeContextValue(value) {
    return normalizeText(value)
        .replace(/\\/g, '\\\\')
        .replace(/\|/g, '\\|')
        .replace(/=/g, '\\=');
}

async function verifyAdminToken(idToken) {
    if (!idToken) {
        const error = new Error('Missing Firebase ID token.');
        error.statusCode = 401;
        throw error;
    }

    const lookupResponse = await fetch(`https://identitytoolkit.googleapis.com/v1/accounts:lookup?key=${firebaseWebApiKey}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ idToken })
    });
    const lookupData = await lookupResponse.json();
    const firebaseUser = lookupData.users?.[0];
    const email = String(firebaseUser?.email || '').toLowerCase();

    if (!lookupResponse.ok || !firebaseUser) {
        const error = new Error(lookupData.error?.message || 'Could not verify Firebase user.');
        error.statusCode = 401;
        throw error;
    }

    if (!adminEmails.includes(email)) {
        const error = new Error('This Firebase user is not allowed to perform admin actions.');
        error.statusCode = 403;
        throw error;
    }

    return firebaseUser;
}

function signCloudinaryParams(params) {
    const payload = Object.keys(params)
        .filter(key => params[key] !== undefined && params[key] !== null && params[key] !== '')
        .sort()
        .map(key => `${key}=${params[key]}`)
        .join('&');

    return crypto
        .createHash('sha1')
        .update(`${payload}${cloudinaryApiSecret}`)
        .digest('hex');
}

function normalizeCloudinaryAssets(assets) {
    if (!Array.isArray(assets)) return [];

    return assets
        .map(asset => ({
            publicId: String(asset.publicId || asset.public_id || '').trim(),
            resourceType: ['image', 'video', 'raw'].includes(asset.resourceType || asset.resource_type)
                ? (asset.resourceType || asset.resource_type)
                : 'raw'
        }))
        .filter(asset => asset.publicId);
}

function normalizeMaterialAssets(assets) {
    if (!Array.isArray(assets)) return [];

    return assets
        .map(asset => {
            const assetType = normalizeText(asset.assetType || asset.type).toLowerCase();
            return {
                assetType: isValidAssetType(assetType) ? assetType : 'question',
                topic: normalizeText(asset.topic),
                pdfUrl: asset.secure_url || asset.secureUrl || asset.pdfUrl || '',
                cloudinaryPublicId: asset.public_id || asset.publicId || asset.cloudinaryPublicId || '',
                cloudinaryResourceType: asset.resource_type || asset.resourceType || asset.cloudinaryResourceType || 'raw',
                cloudinaryAssetId: asset.asset_id || asset.assetId || asset.cloudinaryAssetId || '',
                bytes: asset.bytes || 0,
                originalFilename: asset.original_filename || asset.originalFilename || ''
            };
        })
        .filter(asset => normalizeText(asset.cloudinaryPublicId));
}

function ensureCloudinaryConfigured(response, requestOrigin) {
    if (!cloudinaryApiKey || !cloudinaryApiSecret) {
        sendJson(response, 500, {
            error: 'Cloudinary is not configured. Set CLOUDINARY_API_KEY and CLOUDINARY_API_SECRET on the server.'
        }, requestOrigin);
        return false;
    }
    return true;
}

async function handleHealth(request, response) {
    sendJson(response, 200, {
        ok: true,
        status: 'Server is running',
        service: 'UIU CSE Question Bank Backend',
        cloudinaryConfigured: Boolean(cloudinaryApiKey && cloudinaryApiSecret),
        cloudName: cloudinaryCloudName,
        uploadFolder: cloudinaryUploadFolder,
        frontendUrl: 'https://uiuqbank.runs-on.dev/'
    }, getRequestOrigin(request));
}

async function handleCloudinaryConfig(request, response) {
    sendJson(response, 200, {
        cloudName: cloudinaryCloudName,
        uploadFolder: cloudinaryUploadFolder,
        signedUploads: Boolean(cloudinaryApiKey && cloudinaryApiSecret)
    }, getRequestOrigin(request));
}

async function handleCloudinarySignUpload(request, response) {
    if (request.method !== 'POST') {
        sendJson(response, 405, { error: 'Method not allowed.' }, getRequestOrigin(request));
        return;
    }

    const requestOrigin = getRequestOrigin(request);
    if (!ensureCloudinaryConfigured(response, requestOrigin)) return;

    try {
        const body = await readJsonBody(request);
        const assetType = normalizeText(body.assetType).toLowerCase();
        const courseCode = normalizeText(body.courseCode).replace(/\s+/g, ' ').toUpperCase();
        const assetLabel = normalizeText(body.assetLabel);
        const requestedResourceType = normalizeText(body.resourceType).toLowerCase();
        const resourceType = ['image', 'video', 'raw', 'auto'].includes(requestedResourceType)
            ? requestedResourceType
            : 'auto';

        if (!isValidAssetType(assetType)) {
            sendJson(response, 400, { error: 'assetType must be "question", "solution", or "note".' }, requestOrigin);
            return;
        }

        if (!courseCode) {
            sendJson(response, 400, { error: 'courseCode is required.' }, requestOrigin);
            return;
        }

        if (!assetLabel) {
            sendJson(response, 400, { error: 'assetLabel is required.' }, requestOrigin);
            return;
        }

        const timestamp = Math.floor(Date.now() / 1000);
        const uploadParams = {
            folder: cloudinaryUploadFolder,
            tags: `uiu-toolkits,question-bank,pending-review,${assetType}`,
            context: `caption=${sanitizeContextValue(assetLabel)}|course=${sanitizeContextValue(courseCode)}|asset=${assetType}`,
            timestamp
        };
        const signature = signCloudinaryParams(uploadParams);

        sendJson(response, 200, {
            cloudName: cloudinaryCloudName,
            apiKey: cloudinaryApiKey,
            signature,
            resourceType,
            uploadUrl: `https://api.cloudinary.com/v1_1/${cloudinaryCloudName}/${resourceType}/upload`,
            uploadParams
        }, requestOrigin);
    } catch (error) {
        console.error('Cloudinary sign upload failed:', error);
        sendJson(response, error.statusCode || 500, {
            error: error.message || 'Could not sign Cloudinary upload.'
        }, requestOrigin);
    }
}

async function destroyCloudinaryAsset(asset) {
    const timestamp = Math.floor(Date.now() / 1000);
    const params = {
        public_id: asset.publicId,
        invalidate: 'true',
        timestamp
    };
    const signature = signCloudinaryParams(params);
    const formData = new URLSearchParams({
        ...params,
        api_key: cloudinaryApiKey,
        signature
    });
    const destroyResponse = await fetch(`https://api.cloudinary.com/v1_1/${cloudinaryCloudName}/${asset.resourceType}/destroy`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
        body: formData
    });
    const data = await destroyResponse.json();

    if (!destroyResponse.ok) {
        throw new Error(data.error?.message || `Cloudinary could not delete ${asset.publicId}.`);
    }

    return {
        publicId: asset.publicId,
        resourceType: asset.resourceType,
        result: data.result || 'unknown'
    };
}

async function mutateCloudinaryTag(asset, tag, action) {
    const timestamp = Math.floor(Date.now() / 1000);
    const signParams = {
        public_ids: asset.publicId,
        timestamp
    };
    const tagForm = new URLSearchParams({
        public_ids: asset.publicId,
        timestamp: String(timestamp),
        api_key: cloudinaryApiKey,
        signature: signCloudinaryParams(signParams)
    });
    const tagResponse = await fetch(
        `https://api.cloudinary.com/v1_1/${cloudinaryCloudName}/${asset.resourceType}/tags/${encodeURIComponent(tag)}/${action}`,
        {
            method: 'POST',
            headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
            body: tagForm
        }
    );
    const tagData = await tagResponse.json();

    if (!tagResponse.ok) {
        throw new Error(tagData.error?.message || `Could not ${action} tag "${tag}" on ${asset.publicId}.`);
    }

    return { action, tag, publicId: asset.publicId, result: tagData };
}

async function updateCloudinaryAssetTags(asset, addTags, removeTags) {
    const results = [];

    for (const tag of removeTags) {
        results.push(await mutateCloudinaryTag(asset, tag, 'remove'));
    }

    for (const tag of addTags) {
        results.push(await mutateCloudinaryTag(asset, tag, 'add'));
    }

    return {
        publicId: asset.publicId,
        resourceType: asset.resourceType,
        tagUpdates: results
    };
}

async function handleCloudinaryDelete(request, response) {
    if (request.method !== 'POST') {
        sendJson(response, 405, { error: 'Method not allowed.' }, getRequestOrigin(request));
        return;
    }

    const requestOrigin = getRequestOrigin(request);
    if (!ensureCloudinaryConfigured(response, requestOrigin)) return;

    try {
        await verifyAdminToken(getBearerToken(request));
        const body = await readJsonBody(request);
        const assets = normalizeCloudinaryAssets(body.assets);

        if (assets.length === 0) {
            sendJson(response, 400, { error: 'No Cloudinary public IDs were provided.' }, requestOrigin);
            return;
        }

        const deleted = [];
        for (const asset of assets) {
            deleted.push(await destroyCloudinaryAsset(asset));
        }

        sendJson(response, 200, { deleted }, requestOrigin);
    } catch (error) {
        console.error('Cloudinary delete failed:', error);
        sendJson(response, error.statusCode || 500, {
            error: error.message || 'Cloudinary delete failed.'
        }, requestOrigin);
    }
}

async function handleCloudinaryApproveAssets(request, response) {
    if (request.method !== 'POST') {
        sendJson(response, 405, { error: 'Method not allowed.' }, getRequestOrigin(request));
        return;
    }

    const requestOrigin = getRequestOrigin(request);
    if (!ensureCloudinaryConfigured(response, requestOrigin)) return;

    try {
        await verifyAdminToken(getBearerToken(request));
        const body = await readJsonBody(request);
        const assets = normalizeCloudinaryAssets(body.assets);

        if (assets.length === 0) {
            sendJson(response, 400, { error: 'No Cloudinary public IDs were provided.' }, requestOrigin);
            return;
        }

        const updated = [];
        for (const asset of assets) {
            updated.push(await updateCloudinaryAssetTags(asset, ['approved'], ['pending-review']));
        }

        sendJson(response, 200, { updated }, requestOrigin);
    } catch (error) {
        console.error('Cloudinary approve assets failed:', error);
        sendJson(response, error.statusCode || 500, {
            error: error.message || 'Cloudinary approve failed.'
        }, requestOrigin);
    }
}

async function handleQuestionsSubmit(request, response) {
    if (request.method !== 'POST') {
        sendJson(response, 405, { error: 'Method not allowed.' }, getRequestOrigin(request));
        return;
    }

    const requestOrigin = getRequestOrigin(request);
    try {
        const body = await readJsonBody(request);
        const submitterName = normalizeText(body.submitterName);
        const submitterEmail = normalizeText(body.submitterEmail).toLowerCase();
        const courseCode = normalizeText(body.courseCode).replace(/\s+/g, ' ').toUpperCase();
        const courseName = normalizeText(body.courseName);
        const topic = normalizeText(body.topic);
        const trimester = normalizeText(body.trimester);
        const examType = normalizeText(body.examType);
        const rawQuestionSet = normalizeText(body.questionSet || body.set).replace(/\s+/g, ' ');
        const setShortMatch = rawQuestionSet.match(/^(?:set\s*)?([a-f1-4])$/i);
        const questionSet = setShortMatch
            ? `Set ${setShortMatch[1].toUpperCase()}`
            : rawQuestionSet.replace(/[^a-zA-Z0-9\s\-]/g, '').slice(0, 24);
        const facultyId = body.facultyId ? Number(body.facultyId) : null;
        const facultyName = normalizeText(body.facultyName);
        const facultyCode = normalizeText(body.facultyCode);
        const questionAsset = body.questionAsset || {};
        const solutionAsset = body.solutionAsset || null;
        const noteAsset = body.noteAsset || null;
        const materialAssets = normalizeMaterialAssets(body.materialAssets);

        const isLab = Boolean(body.isLab || body.credits === 1 || Number(body.credits) === 1);
        const credits = body.credits ? Number(body.credits) : (isLab ? 1 : 3);

        if (!isValidContactEmail(submitterEmail)) {
            sendJson(response, 400, { error: 'A valid contact email is required.' }, requestOrigin);
            return;
        }

        if (!courseCode || !courseName || !topic) {
            sendJson(response, 400, { error: 'courseCode, courseName, and topic are required.' }, requestOrigin);
            return;
        }

        if (isLab && !facultyName && !facultyId) {
            sendJson(response, 400, { error: 'Faculty selection is strictly required for Lab courses.' }, requestOrigin);
            return;
        }

        const legacyQuestionPublicId = normalizeText(questionAsset.public_id || questionAsset.publicId);
        if (materialAssets.length === 0 && !legacyQuestionPublicId) {
            sendJson(response, 400, { error: 'At least one uploaded question, solution, or note asset is required.' }, requestOrigin);
            return;
        }

        const normalizedLegacyAssets = materialAssets.length > 0
            ? materialAssets
            : normalizeMaterialAssets([
                { ...questionAsset, assetType: 'question', topic },
                solutionAsset ? { ...solutionAsset, assetType: 'solution', topic } : null,
                noteAsset ? { ...noteAsset, assetType: 'note', topic } : null
            ].filter(Boolean));
        const primaryQuestion = normalizedLegacyAssets.find(asset => asset.assetType === 'question') || null;
        const primarySolution = normalizedLegacyAssets.find(asset => asset.assetType === 'solution') || null;
        const primaryNote = normalizedLegacyAssets.find(asset => asset.assetType === 'note') || null;

        const rawTokenString = `${courseCode} ${courseName} ${topic} ${questionSet} ${facultyName} ${facultyCode}`;
        const searchTokens = [...new Set(
            rawTokenString
                .toLowerCase()
                .replace(/[^a-z0-9\s]/g, ' ')
                .split(/\s+/)
                .map(t => t.trim())
                .filter(Boolean)
        )];

        sendJson(response, 200, {
            success: true,
            message: 'Question-bank metadata validated. Save this submission to Firestore from the client.',
            submission: {
                title: `${courseCode} - ${courseName} ${topic}`,
                courseCode,
                courseName,
                credits,
                isLab,
                topic,
                trimester,
                examType,
                questionSet,
                facultyId,
                facultyName,
                facultyCode,
                searchTokens,
                submitterName,
                submitterEmail,
                status: 'pending',
                assetTypes: [...new Set(normalizedLegacyAssets.map(asset => asset.assetType))],
                materialAssets: normalizedLegacyAssets,
                pdfUrl: primaryQuestion?.pdfUrl || '',
                cloudinaryPublicId: primaryQuestion?.cloudinaryPublicId || '',
                cloudinaryResourceType: primaryQuestion?.cloudinaryResourceType || '',
                cloudinaryAssetId: primaryQuestion?.cloudinaryAssetId || '',
                bytes: primaryQuestion?.bytes || 0,
                originalFilename: primaryQuestion?.originalFilename || '',
                solutionPdfUrl: primarySolution?.pdfUrl || '',
                solutionCloudinaryPublicId: primarySolution?.cloudinaryPublicId || '',
                solutionCloudinaryResourceType: primarySolution?.cloudinaryResourceType || '',
                solutionCloudinaryAssetId: primarySolution?.cloudinaryAssetId || '',
                solutionBytes: primarySolution?.bytes || 0,
                solutionOriginalFilename: primarySolution?.originalFilename || '',
                notePdfUrl: primaryNote?.pdfUrl || '',
                noteCloudinaryPublicId: primaryNote?.cloudinaryPublicId || '',
                noteCloudinaryResourceType: primaryNote?.cloudinaryResourceType || '',
                noteCloudinaryAssetId: primaryNote?.cloudinaryAssetId || '',
                noteBytes: primaryNote?.bytes || 0,
                noteOriginalFilename: primaryNote?.originalFilename || ''
            }
        }, requestOrigin);
    } catch (error) {
        console.error('Question submit validation failed:', error);
        sendJson(response, error.statusCode || 500, {
            error: error.message || 'Question submit failed.'
        }, requestOrigin);
    }
}

async function handleQuestionsNotify(request, response) {
    if (request.method !== 'POST') {
        sendJson(response, 405, { error: 'Method not allowed.' }, getRequestOrigin(request));
        return;
    }

    const requestOrigin = getRequestOrigin(request);

    try {
        await verifyAdminToken(getBearerToken(request));
        const body = await readJsonBody(request);
        
        const recipientEmail = normalizeText(body.email).toLowerCase();
        const status = normalizeText(body.status).toLowerCase(); 
        const courseCode = normalizeText(body.courseCode);
        const courseName = normalizeText(body.courseName);
        const examType = normalizeText(body.examType);
        const trimester = normalizeText(body.trimester);
        const topic = normalizeText(body.topic);
        const materialLabel = normalizeText(body.materialLabel) || 'question-bank material';

        if (!recipientEmail || !status || !courseCode) {
            sendJson(response, 400, { error: 'email, status, and courseCode are required.' }, requestOrigin);
            return;
        }

        if (!smtpUser || !smtpPass) {
            console.warn('SMTP configuration values are missing. Email notifications skipped.');
            sendJson(response, 200, { success: true, message: 'Notification skipped due to missing SMTP details.' }, requestOrigin);
            return;
        }

        const transporter = nodemailer.createTransport({
            host: smtpHost,
            port: smtpPort,
            secure: smtpPort === 465,
            auth: {
                user: smtpUser,
                pass: smtpPass
            }
        });

        const isApproved = status === 'approved';
        const subject = isApproved 
            ? `Approved: Your ${materialLabel} submission for ${courseCode}`
            : `Rejected: Your ${materialLabel} submission for ${courseCode}`;

        const textMessage = isApproved
            ? `Hello,\n\nYour ${materialLabel} submission for ${courseCode} (${courseName})${topic ? ` on "${topic}"` : ''}${examType ? ` : ${examType}` : ''}${trimester ? ` (${trimester})` : ''} has been approved by the administrator. It is now visible in the public UIU Question Bank.\n\nThank you for your contribution.\n\nBest regards,\nUIU Toolkits Team`
            : `Hello,\n\nWe regret to inform you that your ${materialLabel} submission for ${courseCode} (${courseName})${topic ? ` on "${topic}"` : ''} has been rejected and deleted from our storage repository. This usually occurs if the file layout is unreadable or if duplicate content already exists.\n\nBest regards,\nUIU Toolkits Team`;

        await transporter.sendMail({
            from: emailFrom,
            to: recipientEmail,
            subject: subject,
            text: textMessage
        });

        sendJson(response, 200, { success: true, message: 'Notification email dispatched successfully.' }, requestOrigin);
    } catch (error) {
        console.error('Failed to dispatch notification email:', error);
        sendJson(response, error.statusCode || 500, {
            error: error.message || 'Could not send email notification.'
        }, requestOrigin);
    }
}

const activeSessions = new Map();

function cleanupExpiredSessions() {
    const now = Date.now();
    for (const [id, lastSeen] of activeSessions.entries()) {
        if (now - lastSeen > 30000) {
            activeSessions.delete(id);
        }
    }
}

async function handlePresenceHeartbeat(request, response) {
    const requestOrigin = getRequestOrigin(request);
    cleanupExpiredSessions();

    if (request.method === 'POST') {
        try {
            const body = await readJsonBody(request);
            const sessionId = body.sessionId || body.id;
            if (sessionId) {
                activeSessions.set(String(sessionId), Date.now());
            }
        } catch (e) {
            // Ignore parse errors if empty ping
        }
    } else if (request.method === 'GET') {
        const url = new URL(request.url, `http://localhost:${port}`);
        const sessionId = url.searchParams.get('sessionId');
        if (sessionId) {
            activeSessions.set(String(sessionId), Date.now());
        }
    }

    cleanupExpiredSessions();
    const liveCount = Math.max(1, activeSessions.size);
    sendJson(response, 200, { ok: true, activeUsers: liveCount }, requestOrigin);
}

async function handleFacultiesList(request, response) {
    const requestOrigin = getRequestOrigin(request);
    try {
        const filePath = path.join(rootDir, 'faculties.json');
        if (!fs.existsSync(filePath)) {
            sendJson(response, 200, [], requestOrigin);
            return;
        }
        const rawData = fs.readFileSync(filePath, 'utf8');
        const faculties = JSON.parse(rawData);
        sendJson(response, 200, faculties, requestOrigin);
    } catch (error) {
        console.error('Failed to read faculties.json:', error);
        sendJson(response, 500, { error: 'Failed to retrieve faculty members.' }, requestOrigin);
    }
}

async function handleFacultiesSync(request, response) {
    if (request.method !== 'POST') {
        sendJson(response, 405, { error: 'Method not allowed.' }, getRequestOrigin(request));
        return;
    }

    const requestOrigin = getRequestOrigin(request);
    try {
        await verifyAdminToken(getBearerToken(request));
        const body = await readJsonBody(request);
        const facultiesList = Array.isArray(body) ? body : (body.faculties || []);

        if (!Array.isArray(facultiesList) || facultiesList.length === 0) {
            sendJson(response, 400, { error: 'A non-empty faculties array is required.' }, requestOrigin);
            return;
        }

        const sanitized = facultiesList.map(item => ({
            id: Number(item.id || item.facultyId),
            name: String(item.name || item.facultyName || '').trim(),
            code: String(item.code || item.facultyCode || '').trim()
        })).filter(item => item.id && item.name);

        const filePath = path.join(rootDir, 'faculties.json');
        fs.writeFileSync(filePath, JSON.stringify(sanitized, null, 2), 'utf8');

        sendJson(response, 200, {
            success: true,
            message: `Successfully synced ${sanitized.length} faculty members.`,
            count: sanitized.length
        }, requestOrigin);
    } catch (error) {
        console.error('Faculties sync failed:', error);
        sendJson(response, error.statusCode || 500, {
            error: error.message || 'Faculties sync failed.'
        }, requestOrigin);
    }
}

const apiRoutes = {
    '/api/health': handleHealth,
    '/api/faculties': handleFacultiesList,
    '/api/faculties/sync': handleFacultiesSync,
    '/api/presence/heartbeat': handlePresenceHeartbeat,
    '/api/presence/active': handlePresenceHeartbeat,
    '/api/cloudinary/config': handleCloudinaryConfig,
    '/api/cloudinary/sign-upload': handleCloudinarySignUpload,
    '/api/cloudinary/delete': handleCloudinaryDelete,
    '/api/cloudinary/approve-assets': handleCloudinaryApproveAssets,
    '/api/questions/submit': handleQuestionsSubmit,
    '/api/questions/upload': handleQuestionsSubmit,
    '/api/questions/notify': handleQuestionsNotify 
};

const server = http.createServer((request, response) => {
    const requestOrigin = getRequestOrigin(request);

    if (request.method === 'OPTIONS') {
        response.writeHead(204, getCorsHeaders(requestOrigin));
        response.end();
        return;
    }

    const url = new URL(request.url, `http://localhost:${port}`);
    const routeHandler = apiRoutes[url.pathname];

    if (routeHandler) {
        if (request.method === 'GET' && url.pathname !== '/api/health' && url.pathname !== '/api/faculties' && url.pathname !== '/api/cloudinary/config' && !url.pathname.startsWith('/api/presence/')) {
            sendJson(response, 405, { error: 'Method not allowed.' }, requestOrigin);
            return;
        }
        routeHandler(request, response);
        return;
    }

    if (url.pathname.startsWith('/api/')) {
        sendJson(response, 404, { error: 'API route not found.' }, requestOrigin);
        return;
    }

    if (url.pathname === '/' || url.pathname === '/index.html' || url.pathname === '/health') {
        const html = `<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Server is Running - UIU CSE Question Bank Backend</title>
    <style>
        * { box-sizing: border-box; margin: 0; padding: 0; }
        body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #080b14; color: #f1f5f9; display: flex; align-items: center; justify-content: center; min-height: 100vh; padding: 1.5rem; }
        .card { background: #111827; border: 1px solid rgba(243, 112, 33, 0.3); border-radius: 20px; padding: 2.5rem 2rem; max-width: 520px; width: 100%; text-align: center; box-shadow: 0 20px 40px rgba(0,0,0,0.6); }
        .badge { display: inline-flex; align-items: center; gap: 0.5rem; background: rgba(16, 185, 129, 0.15); color: #10b981; border: 1px solid rgba(16, 185, 129, 0.3); padding: 0.4rem 1.25rem; border-radius: 9999px; font-weight: 700; font-size: 0.95rem; margin-bottom: 1.5rem; }
        .pulse { width: 10px; height: 10px; background: #10b981; border-radius: 50%; display: inline-block; box-shadow: 0 0 12px #10b981; animation: pulse 1.8s infinite; }
        @keyframes pulse { 0% { transform: scale(0.95); box-shadow: 0 0 0 0 rgba(16, 185, 129, 0.7); } 70% { transform: scale(1); box-shadow: 0 0 0 10px rgba(16, 185, 129, 0); } 100% { transform: scale(0.95); box-shadow: 0 0 0 0 rgba(16, 185, 129, 0); } }
        h1 { font-size: 1.75rem; color: #f37021; margin-bottom: 0.75rem; font-weight: 800; }
        p { color: #94a3b8; font-size: 0.95rem; line-height: 1.6; margin-bottom: 1.75rem; }
        .info-box { background: rgba(255,255,255,0.03); border: 1px solid rgba(255,255,255,0.08); border-radius: 12px; padding: 1rem; text-align: left; font-family: monospace; font-size: 0.825rem; color: #cbd5e1; margin-bottom: 1.75rem; }
        .info-box div { margin-bottom: 0.4rem; }
        .info-box div:last-child { margin-bottom: 0; }
        .btn { display: inline-flex; align-items: center; justify-content: center; gap: 0.5rem; background: linear-gradient(135deg, #f37021, #ff9f45); color: #fff; text-decoration: none; padding: 0.85rem 1.75rem; border-radius: 10px; font-weight: 700; font-size: 0.95rem; transition: transform 0.2s, box-shadow 0.2s; box-shadow: 0 4px 15px rgba(243, 112, 33, 0.4); }
        .btn:hover { transform: translateY(-2px); box-shadow: 0 6px 20px rgba(243, 112, 33, 0.6); }
    </style>
</head>
<body>
    <div class="card">
        <div class="badge"><span class="pulse"></span> Server is Running</div>
        <h1>UIU CSE Question Bank</h1>
        <p>Backend API Server is active and operational. Connected to Firebase & Cloudinary storage.</p>
        <div class="info-box">
            <div><strong>Status:</strong> 200 OK (Server is Running)</div>
            <div><strong>Backend:</strong> https://uiuquestionbank-production.up.railway.app</div>
            <div><strong>Frontend:</strong> https://uiuqbank.runs-on.dev/</div>
        </div>
        <a href="https://uiuqbank.runs-on.dev/#upload" class="btn">Go to Upload Page 🚀</a>
    </div>
</body>
</html>`;
        response.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' });
        response.end(html);
        return;
    }

    const pathname = url.pathname === '/' ? '/index.html' : (pageAliases[url.pathname] || url.pathname);
    const requestedPath = path.normalize(path.join(rootDir, decodeURIComponent(pathname)));
    const relativePath = path.relative(rootDir, requestedPath);
    if (relativePath.startsWith('..') || path.isAbsolute(relativePath)) {
        response.writeHead(403, { 'Content-Type': 'text/plain; charset=utf-8' });
        response.end('Forbidden');
        return;
    }

    fs.stat(requestedPath, (error, stats) => {
        if (error || !stats.isFile()) {
            response.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' });
            response.end('Not found');
            return;
        }

        sendFile(response, requestedPath);
    });
});

server.listen(port, '0.0.0.0', () => {
    console.log(`UIU Toolkits backend running at http://localhost:${port}`);
    console.log(`Dashboard: http://localhost:${port}/dashboard.html`);
    console.log(`Upload: http://localhost:${port}/upload.html`);
    console.log(`All courses: http://localhost:${port}/courses.html`);
});
