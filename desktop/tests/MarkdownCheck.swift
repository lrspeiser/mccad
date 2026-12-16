import AppKit
import SwiftUI

@main @MainActor enum MarkdownCheck {
    static func main() throws {
        let source = #"""
        ## Saved placement references

        \| Component | X position (mm) |

        \|---|---:|

        \| Left side plate | −228.60 to −226.06 |

        \| Intake baseplate | −227.39 to +227.39 |

        \| Right side plate | +226.06 to +228.60 |

        \| Robot overall | −419.13 to +419.13 |
        """#
        let blocks = ChatMarkdown.blocks(source)
        precondition(blocks.count == 2 && blocks[0].heading == 2)
        precondition(blocks[1].columns.count == 2 && blocks[1].columns[1].alignment == .right)
        precondition(blocks[1].cells.count == 5)
        precondition(String(blocks[1].cells[4][1].characters) == "−419.13 to +419.13")
        let literal = "~~~\n| a | b |\n|---|---|\n| x | y |\n~~~"
        precondition(ChatMarkdown.blocks(literal).first?.code == true)
        let cells = ChatMarkdown.blocks("| Part | Distance |\n|---|---|\n| **One** \\| two | 2 |")[0].cells
        precondition(String(cells[1][0].characters) == "One | two")
        let item = ChatMarkdown.blocks("1. A\n2. B\n\n> C")
        precondition(item[1].marker == "2." && item[2].quote)
        precondition(ChatMarkdown.blocks("[link](file:///tmp/test)").first?.text.link == nil)
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.accessory)
        let content = ChatMarkdown(source).font(.body).lineSpacing(2)
            .frame(width: 302, alignment: .leading).padding(16).background(.background)
        let view = NSHostingView(rootView: content)
        let window = NSWindow(contentRect: NSRect(origin: .zero, size: view.fittingSize),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.contentView = view
        window.orderBack(nil)
        view.layoutSubtreeIfNeeded()
        let rep = view.bitmapImageRepForCachingDisplay(in: view.bounds)!
        view.cacheDisplay(in: view.bounds, to: rep)
        try rep.representation(using: .png, properties: [:])!.write(
            to: URL(fileURLWithPath: CommandLine.arguments[1]))
        print("Markdown checks passed",view.bounds)
    }
}
