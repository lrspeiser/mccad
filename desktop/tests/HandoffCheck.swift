import AppKit
import Foundation

@main @MainActor enum HandoffCheck {
    static func main() throws {
        precondition(ProcessInfo.processInfo.environment["MCCAD_OUT"] != nil)
        precondition(ChatHandoff.webHosts("Design it with https://example.org/part?size=6 and https://github.com/acme/arm/tree/main/guide.") == ["example.org","github.com"])
        precondition(ChatHandoff.webHosts("Send a note to person@example.com or open file:///tmp/drawing.step").isEmpty)
        precondition(ChatHandoff.webHosts("Make it 2.5 mm longer.").isEmpty)
        let folder = "https://github.com/acme/arm/tree/main/tools"
        precondition(ProjectConnections.githubLink("Check " + folder + " please") == folder)
        precondition(ProjectConnections.githubLink(folder + "?secret=private").isEmpty)
        precondition(ProjectConnections.githubLink("https://github.com.example.org/arm/repo").isEmpty)
        precondition(ProjectConnections.githubLink(folder+" and "+folder+"/v2").isEmpty)
        precondition(ProjectConnections.folderType("Check https://drive.google.com/drive/folders/demo") == "Google Drive")
        precondition(ProjectConnections.folderType("Check https://cad.onshape.com/documents/demo") == "CAD exports")
        let chat = CADChatState()
        let input = String(repeating:"test é 👀\n",count:640)
        precondition(input.utf8.count > 4_000 && input.utf8.count < ChatComposer.maxBytes)
        precondition(ChatComposer.height(input,first:false) > 108)
        precondition(ChatComposer.height("hello",first:false) == 64)
        let command = CommandLine.arguments[1]
        if command == "check" {
            let item = chat.history.handoff!
            let state = WorkflowState()
            state.open(chat.history.key)
            let reply = state.document.activity!.first { $0.id == item.resultID }!
            precondition(reply.client == item.client && reply.text == "The bracket has two holes.")
            precondition(reply.origin == item.topic && reply.topic.id == "electrical")
            print("Received " + item.client + " result in " + item.topic)
        } else {
            chat.selectTopic(.electrical)
            let key = chat.history.key
            let item = ChatHandoff(topic:chat.topic,client:command,task:input.trimmingCharacters(in:.whitespacesAndNewlines))
            chat.draft = input
            precondition(!chat.setHandoff(item,for:CADProjectKey(project:"wrong"),topic:chat.topic))
            precondition(chat.setHandoff(item,for:key,topic:chat.topic))
            precondition(chat.draft.isEmpty && chat.history.handoff?.id == item.id)
            precondition(ChatHandoff.repositories("Read https://github.com/acme/bracket.git") == ["acme/bracket"])
            precondition(ChatHandoff.repositories("https://github.com/acme/bracket/tree/main") == ["acme/bracket"])
            precondition(ChatHandoff.repositories("https://example.com/https://github.com/acme/bracket").isEmpty)
            precondition(ChatHandoff.repositories("https://github.com.evil.invalid/acme/bracket").isEmpty)
            precondition(chat.setHandoff(nil,for:key,topic:chat.topic))
            precondition(chat.draft == item.task)
            precondition(chat.setHandoff(item,for:key,topic:chat.topic))
            print(key.project,key.branch,item.id)
        }
    }
}
