/** @odoo-module **/

import { Component, onMounted, onPatched, useRef, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

/**
 * Split text into lines and inline bold/code segments safely for Owl rendering.
 */
function parseFormattedLines(text) {
    const raw = (text || "").replace(/\r\n/g, "\n");
    return raw.split("\n").map((line) => {
        const tokens = [];
        const regex = /(\*\*[^*]+\*\*|`[^`]+`)/g;
        let lastIndex = 0;
        let match;
        while ((match = regex.exec(line)) !== null) {
            if (match.index > lastIndex) {
                tokens.push({ type: "text", value: line.slice(lastIndex, match.index) });
            }
            const token = match[0];
            if (token.startsWith("**")) {
                tokens.push({ type: "bold", value: token.slice(2, -2) });
            } else {
                tokens.push({ type: "code", value: token.slice(1, -1) });
            }
            lastIndex = regex.lastIndex;
        }
        if (lastIndex < line.length) {
            tokens.push({ type: "text", value: line.slice(lastIndex) });
        }
        if (tokens.length === 0) {
            tokens.push({ type: "text", value: "" });
        }
        return tokens;
    });
}

export class ThuHoaiAiChatBubble extends Component {
    static template = "thuhoai_ai_assistant.ChatBubble";
    static props = {};

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.messageListRef = useRef("messageList");

        this.state = useState({
            isOpen: false,
            isExpanded: false,
            isLoading: false,
            loadedOnce: false,
            hasApiKey: true,
            isManager: false,
            userName: "",
            modelName: "llama-3.3-70b-versatile",
            quickPrompts: [],
            messages: [],
            draft: "",
        });

        onMounted(() => {
            this.loadState();
        });

        onPatched(() => {
            if (this.state.isOpen && this.messageListRef.el) {
                const el = this.messageListRef.el;
                el.scrollTop = el.scrollHeight;
            }
        });
    }

    async loadState() {
        try {
            const data = await this.orm.call("thuhoai.ai.assistant", "get_chat_state", []);
            if (data) {
                this.state.userName = data.user_name || "";
                this.state.isManager = Boolean(data.is_manager);
                this.state.hasApiKey = Boolean(data.has_api_key);
                this.state.modelName = data.model_name || "llama-3.3-70b-versatile";
                this.state.quickPrompts = data.quick_prompts || [];
                this.state.messages = data.messages || [];
                this.state.loadedOnce = true;
            }
        } catch {
            // Silent ignore if session is not initialized yet
        }
    }

    async toggleChat() {
        this.state.isOpen = !this.state.isOpen;
        if (this.state.isOpen) {
            await this.loadState();
        }
    }

    toggleExpand() {
        this.state.isExpanded = !this.state.isExpanded;
    }

    formatMessage(content) {
        return parseFormattedLines(content);
    }

    async sendPrompt(text) {
        const question = (text !== undefined ? text : this.state.draft).trim();
        if (!question || this.state.isLoading) {
            return;
        }
        if (text === undefined) {
            this.state.draft = "";
        }

        const tempUserMsg = {
            id: `tmp_${Date.now()}`,
            role: "user",
            content: question,
            tools_used: "",
        };
        this.state.messages = [...this.state.messages, tempUserMsg];
        this.state.isLoading = true;

        try {
            const res = await this.orm.call("thuhoai.ai.assistant", "ask", [question]);
            if (res && Array.isArray(res.messages)) {
                this.state.messages = res.messages;
            } else if (res && res.answer) {
                this.state.messages = [
                    ...this.state.messages,
                    {
                        id: `ans_${Date.now()}`,
                        role: "assistant",
                        content: res.answer,
                        tools_used: (res.tools_used || []).join(", "),
                    },
                ];
            }
            if (res && res.missing_key) {
                this.state.hasApiKey = false;
            } else if (res && !res.missing_key) {
                this.state.hasApiKey = true;
            }
        } catch (err) {
            this.state.messages = [
                ...this.state.messages,
                {
                    id: `err_${Date.now()}`,
                    role: "assistant",
                    content: "Không thể gửi câu hỏi tới hệ thống lúc này. Vui lòng thử lại.",
                    tools_used: "",
                },
            ];
        } finally {
            this.state.isLoading = false;
        }
    }

    async onClearHistory() {
        if (this.state.isLoading) {
            return;
        }
        try {
            await this.orm.call("thuhoai.ai.assistant", "clear_history", []);
            this.state.messages = [];
        } catch {
            // Ignore transient unlink errors
        }
    }

    async openSettings() {
        this.state.isOpen = false;
        await this.action.doAction("base_setup.action_general_configuration");
    }

    onKeydown(ev) {
        if (ev.key === "Enter" && !ev.shiftKey) {
            ev.preventDefault();
            this.sendPrompt();
        }
    }
}

registry.category("main_components").add("thuhoai_ai_assistant.ChatBubble", {
    Component: ThuHoaiAiChatBubble,
});
