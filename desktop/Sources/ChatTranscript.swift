import SwiftUI
import AppKit

/// The read surface is a single native selection. Buttons are siblings of the
/// glyphs, so dragging through several messages never selects UI labels or icons.
struct TranscriptEntry: Equatable, Identifiable {
    let id: String
    let author: String
    let text: String
    var mine = false
    var update = false
    var literal = false
    var action: String?
    var symbol = "arrow.up.right.square"

    var source: String { author + "\n" + text }
}

struct ChatTranscript: NSViewRepresentable {
    let identity: String
    let entries: [TranscriptEntry]
    let action: (String) -> Void
    let reuse: ((String) -> Void)?

    func sizeThatFits(_ proposal:ProposedViewSize, nsView:NSScrollView, context:Context) -> CGSize? {
        guard let width = proposal.width, let height = proposal.height,
              width.isFinite, height.isFinite else { return nil }
        return CGSize(width:width,height:height)
    }

    func makeNSView(context: Context) -> NSScrollView {
        let scroll = TranscriptScroll()
        scroll.drawsBackground = false
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        let storage = NSTextStorage()
        let layout = NSLayoutManager()
        storage.addLayoutManager(layout)
        let container = NSTextContainer(containerSize: NSSize(width: 350, height: CGFloat.greatestFiniteMagnitude))
        layout.addTextContainer(container)
        container.widthTracksTextView = true
        let view = TranscriptView(frame: NSRect(x:0,y:0,width:350,height:1), textContainer:container)
        view.minSize = .zero
        view.maxSize = NSSize(width:CGFloat.greatestFiniteMagnitude,height:CGFloat.greatestFiniteMagnitude)
        view.isVerticallyResizable = true
        view.isHorizontallyResizable = false
        view.autoresizingMask = [.width]
        view.textContainerInset = NSSize(width:12,height:14)
        view.drawsBackground = false
        view.isEditable = false
        view.isSelectable = true
        view.isRichText = true
        view.usesFindBar = true
        view.linkTextAttributes = [.foregroundColor:NSColor(OutpacePalette.teal),
                                   .underlineStyle:NSUnderlineStyle.single.rawValue]
        view.setAccessibilityIdentifier("thread-transcript")
        view.setAccessibilityLabel("Conversation")
        scroll.documentView = view
        return scroll
    }

    func updateNSView(_ scroll: NSScrollView, context: Context) {
        guard let view = scroll.documentView as? TranscriptView else { return }
        view.openItem = action
        view.reuse = reuse
        view.render(entries, identity: identity)
    }
}

private final class TranscriptScroll: NSScrollView {
    override func layout() {
        super.layout()
        (documentView as? TranscriptView)?.fit(to:contentSize)
    }
}

@MainActor final class TranscriptView: NSTextView {
    private(set) var rows = [TranscriptEntry]()
    private var threadID = ""
    private var offsets = [Int]()
    private var controls = [NSButton]()
    var openItem: ((String) -> Void)?
    var reuse: ((String) -> Void)?
    private var pendingScroll = false

    override func copy(_ sender: Any?) {
        let selection = selectedRange()
        guard selection.length > 0 else { return }
        // A complete selection preserves the source Markdown including tables.
        let text = selection.length == (string as NSString).length
            ? rows.filter { $0.id != "live-activity" }.map(\.source).joined(separator:"\n\n")
            : (string as NSString).substring(with: selection)
        putOnClipboard(text)
    }

    override func menu(for event: NSEvent) -> NSMenu? {
        let menu = NSMenu()
        let index = characterIndexForInsertion(at: convert(event.locationInWindow, from:nil))
        if let row = offsets.lastIndex(where: { $0 <= index }) {
            menu.addItem(withTitle:"Copy message", action:#selector(copyRow(_:)),keyEquivalent:"").tag = row
            if reuse != nil && rows[row].mine {
                menu.addItem(withTitle:"Edit and resend…",action:#selector(editRow(_:)),keyEquivalent:"").tag = row
            }
        }
        menu.addItem(withTitle:"Select All",action:#selector(selectAll(_:)),keyEquivalent:"a")
        if selectedRange().length > 0 {
            menu.addItem(withTitle:"Copy",action:#selector(copy(_:)),keyEquivalent:"c")
        }
        for item in menu.items { item.target = self }
        return menu
    }

    @objc private func editRow(_ sender:NSMenuItem) {
        if rows.indices.contains(sender.tag) { reuse?(rows[sender.tag].text) }
    }

    @objc private func copyRow(_ sender: NSObject) {
        let index = (sender as? NSButton)?.tag ?? (sender as? NSMenuItem)?.tag ?? -1
        guard rows.indices.contains(index) else { return }
        putOnClipboard(rows[index].text)
        if let button = sender as? NSButton {
            let image = NSImage(systemSymbolName:"doc.on.doc",accessibilityDescription:"Copy message")
            button.image = NSImage(systemSymbolName:"checkmark", accessibilityDescription:"Copied")
            DispatchQueue.main.asyncAfter(deadline:.now()+1) { [weak button] in
                button?.image = image
            }
        }
    }

    @objc private func openRow(_ sender:NSButton) {
        guard rows.indices.contains(sender.tag) else { return }
        openItem?(rows[sender.tag].id)
    }

    private func addControl(_ index:Int, title:String, symbol:String, action:Selector) {
        let button = NSButton(image:NSImage(systemSymbolName:symbol, accessibilityDescription:title) ?? NSImage(),
                              target:self,action:action)
        button.tag = index
        button.toolTip = title
        button.isBordered = false
        button.contentTintColor = action == #selector(copyRow(_:)) ? .secondaryLabelColor : NSColor(OutpacePalette.teal)
        button.setAccessibilityLabel(title)
        button.setAccessibilityIdentifier(action == #selector(copyRow(_:)) ? "copy-message" : "open-attachment")
        controls.append(button)
        addSubview(button)
    }

    func fit(to size:CGSize) {
        guard size.width > 80, size.height > 0, let layoutManager, let textContainer else { return }
        if frame.width != size.width { setFrameSize(NSSize(width:size.width,height:frame.height)) }
        layoutManager.ensureLayout(for:textContainer)
        let height = max(size.height,ceil(layoutManager.usedRect(for:textContainer).maxY + 2 * textContainerInset.height + 18))
        if height != frame.height { setFrameSize(NSSize(width:size.width,height:height)) }
        for button in controls where offsets.indices.contains(button.tag) {
            let glyph = layoutManager.glyphIndexForCharacter(at:offsets[button.tag])
            let line = layoutManager.lineFragmentRect(forGlyphAt:glyph, effectiveRange:nil)
            let baseline = line.minY + layoutManager.location(forGlyphAt:glyph).y
            let x = bounds.width - (button.action == #selector(copyRow(_:)) ? 38 : 66)
            var top = baseline - 17
            // Put the action at the foot of a reply longer than the viewport.
            // It remains reachable when the chat scrolls to the newest answer.
            let end = button.tag+1 < offsets.count ? offsets[button.tag+1] : textStorage?.length ?? 0
            if end > offsets[button.tag] {
                let last = layoutManager.glyphIndexForCharacter(at:end-1)
                let bottom = layoutManager.lineFragmentRect(forGlyphAt:last,effectiveRange:nil).maxY
                if bottom - top > max(260,size.height-45) { top = bottom }
            }
            button.frame = CGRect(x:x,y:textContainerOrigin.y+top,width:24,height:24).integral
        }
        if pendingScroll {
            pendingScroll = false
            scroll(NSPoint(x:0,y:max(0,height-size.height)))
        }
    }

    func render(_ next:[TranscriptEntry], identity:String) {
        let switched = threadID != identity
        guard switched || rows != next, let storage = textStorage else { return }
        let selection = selectedRange()
        let nearEnd = visibleRect.maxY >= bounds.height - 40
        // Append or re-render just the streaming tail. Preserve existing selection
        // and the reader's position when replies arrive above an open composer.
        let prefix = switched ? 0 : zip(rows,next).prefix(while: { $0 == $1 }).count
        let start = prefix < offsets.count ? offsets[prefix] : storage.length
        controls.removeAll { button in
            guard button.tag >= prefix else { return false }
            button.removeFromSuperview()
            return true
        }
        offsets.removeLast(offsets.count-prefix)
        rows = next
        threadID = identity
        storage.beginEditing()
        storage.deleteCharacters(in:NSRange(location:start,length:storage.length-start))
        for i in prefix..<next.count {
            let row = next[i]
            offsets.append(storage.length)
            let heading = NSMutableParagraphStyle()
            heading.paragraphSpacingBefore = i == 0 ? 0 : 20
            heading.paragraphSpacing = 6
            heading.tailIndent = -55
            heading.minimumLineHeight = 18
            let color = row.mine ? NSColor(OutpacePalette.teal) : NSColor.secondaryLabelColor
            storage.append(NSAttributedString(string:row.author+"\n",attributes:[
                .font:NSFont.systemFont(ofSize:12,weight:.semibold), .foregroundColor:color, .paragraphStyle:heading]))
            storage.append(Self.body(row))
            // The trailing separator belongs to this row, including on incremental updates.
            storage.append(NSAttributedString(string:"\n"))
            addControl(i,title:"Copy message",symbol:"doc.on.doc",action:#selector(copyRow(_:)))
            if let title = row.action {
                addControl(i,title:title,symbol:row.symbol,action:#selector(openRow(_:)))
            }
        }
        storage.endEditing()
        if !switched && NSMaxRange(selection) <= storage.length { setSelectedRange(selection) }
        else { setSelectedRange(NSRange(location:0,length:0)) }
        pendingScroll = switched || (nearEnd && selection.length == 0)
        enclosingScrollView?.needsLayout = true
    }

    private static func body(_ row:TranscriptEntry) -> NSAttributedString {
        let result = NSMutableAttributedString()
        let paragraph = NSMutableParagraphStyle()
        paragraph.lineSpacing = 3
        paragraph.paragraphSpacing = 5
        let base: [NSAttributedString.Key: Any] = [
            .font:NSFont.systemFont(ofSize:14), .paragraphStyle:paragraph,
            .foregroundColor:row.update ? NSColor.secondaryLabelColor : NSColor.labelColor
        ]
        if row.mine || row.literal { return NSAttributedString(string:row.text,attributes:base) }
        for block in ChatMarkdown.blocks(row.text) {
            if result.length > 0 { result.append(NSAttributedString(string:"\n",attributes:base)) }
            if !block.cells.isEmpty {
                let table = block.cells.map { $0.map { String($0.characters) }.joined(separator:"  ·  ") }.joined(separator:"\n")
                result.append(NSAttributedString(string:table,attributes:base))
                continue
            }
            if let marker = block.marker {
                result.append(NSAttributedString(string:String(repeating:"  ",count:min(block.indent,4))+marker+" ",attributes:base))
            }
            for run in block.text.runs {
                var attributes = base
                let intent = run.inlinePresentationIntent ?? []
                if block.heading != nil || intent.contains(.stronglyEmphasized) {
                    attributes[.font] = NSFont.systemFont(ofSize:block.heading == nil ? 14 : 15,weight:.semibold)
                } else if block.code || intent.contains(.code) {
                    attributes[.font] = NSFont.monospacedSystemFont(ofSize:12,weight:.regular)
                } else if intent.contains(.emphasized) { attributes[.font] = NSFontManager.shared.convert(NSFont.systemFont(ofSize:14),toHaveTrait:.italicFontMask) }
                if let link = run.link { attributes[.link] = link }
                result.append(NSAttributedString(string:String(block.text[run.range].characters),attributes:attributes))
            }
        }
        return result.length == 0 ? NSAttributedString(string:row.text,attributes:base) : result
    }
}
