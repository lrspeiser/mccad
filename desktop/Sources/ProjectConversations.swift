import Foundation

// Chat identity is independent of the canvas or tool the user is looking at.
// Only the project owns CAD and the agent session. Never fork either for a chat.
struct ProjectConversation: Codable, Identifiable, Equatable {
    let id: String
    let name: String
    static func validID(_ value:String) -> Bool {
        value.utf8.count == 39 && value.range(of:"^custom-[a-f0-9]{32}$",options:.regularExpression) != nil
    }

    static func normalized(_ value:String) -> String {
        value.split(whereSeparator:\.isWhitespace).joined(separator:" ")
    }
}

extension CADChatHistory {
    var conversations:[ProjectConversation] { customChats ?? [] }
    func customName(_ id:String) -> String? {
        conversations.first { $0.id == id }?.name
    }
    var restoredTopic:String {
        if let id=lastTopic, customName(id) != nil {return id}
        return WorkspacePanel.topic(lastTopic).id
    }
    func titleForChat(_ id:String) -> String {
        customName(id) ?? threadName(.topic(id))
    }
    func canNameChat(_ raw:String) -> Bool {
        let name=ProjectConversation.normalized(raw)
        guard (1...64).contains(name.unicodeScalars.count), !name.contains("://"),
              !name.unicodeScalars.contains(where:CharacterSet.controlCharacters.contains) else {return false}
        let reserved = ["Projects","Trash","All messages","Generated files"] + WorkspacePanel.allCases.flatMap {
            [$0.rawValue,$0.threadTitle,threadName($0)]
        }
        return !(reserved + conversations.map(\.name)).contains { $0.caseInsensitiveCompare(name) == .orderedSame }
    }
    mutating func registerChat(id:String,name:String) -> Bool {
        guard ProjectConversation.validID(id) else {return false}
        if let saved=customName(id) {return saved == name}
        guard canNameChat(name) else {return false}
        customChats=conversations+[.init(id:id,name:ProjectConversation.normalized(name))]
        return true
    }
}
