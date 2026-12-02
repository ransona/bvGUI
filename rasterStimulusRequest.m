function reply = rasterStimulusRequest(params, action, cancelled)
%RASTERSTIMULUSREQUEST Separate opto_raster client; no opto_2p/SLM commands.
if nargin < 3, cancelled=@()false; end
if ~strcmpi(strtrim(char(params.enable)),'1') && ~strcmpi(strtrim(char(params.enable)),'true')
    reply=struct('status','disabled'); return;
end
host=char(params.host); port=str2double(params.port);
persistent durations
if isempty(durations), durations=containers.Map('KeyType','char','ValueType','double'); end
assert(~isfield(params,'duration'),'Remove duration from opto_raster; it belongs to the schema pattern.');
common=any(strcmpi(strtrim(char(params.common_schema)),{'1','true'}));
assert(any(strcmpi(strtrim(char(params.common_schema)),{'0','1','true','false'})), ...
    'common_schema must be 0/1 or true/false.');
mouse=''; if isfield(params,'mouse_id'), mouse=char(params.mouse_id); end
assert(common || ~isempty(mouse),'Mouse-specific raster schema requires the experiment mouse ID.');
identity=sprintf('%s:%d/%s/%s/%s/%d',host,port,mouse,params.schema_name,params.pattern_name,common);
assert(~isempty(host) && isfinite(port) && port>=1 && port<=65535 && port==round(port), ...
    'Configure the opto_raster host and UDP port.');
if isfield(params,'external_trigger')
    externalValue=lower(strtrim(char(params.external_trigger)));
    assert(any(strcmp(externalValue,{'0','1','true','false'})), ...
        'external_trigger must be 0/1 or true/false.');
else
    % A UDP raster request defaults to a physical external arm.
    externalValue='1';
end
switch action
    case 'start'
        request=struct('action','raster_stimulus', ...
            'request_id',char(java.util.UUID.randomUUID()), ...
            'schema_name',char(params.schema_name),'pattern_name',char(params.pattern_name), ...
            'mouse_id',mouse,'common_schema',common,'external_trigger',any(strcmp(externalValue,{'1','true'})));
        if request.external_trigger && ~isempty(strtrim(params.external_arm_source))
            request.external_arm_source=char(params.external_arm_source);
        end
        reply=sendRequest(request,60);
        assert(strcmp(reply.status,'ready') && strcmp(reply.request_id,request.request_id), ...
            'Raster preparation failed: %s',jsonencode(reply));
        assert(isfield(reply,'duration_s') && isfinite(reply.duration_s) && reply.duration_s>0, ...
            'Raster server did not return the schema pattern duration.');
        durations(identity)=reply.duration_s;
    case 'wait'
        assert(isKey(durations,identity),'Start the raster pattern before waiting for completion.');
        duration=durations(identity);
        timeout=str2double(params.trigger_timeout);
        assert(isfinite(timeout) && timeout>0,'trigger_timeout must be positive finite seconds.');
        if any(strcmpi(externalValue,{'0','false'})), timeout=0; end
        deadline=tic;
        while toc(deadline)<duration+timeout+5
            drawnow limitrate;
            assert(~cancelled(),'Raster trial aborted.');
            reply=sendRequest(struct('action','raster_status'),5);
            assert(strcmp(reply.status,'ready'),'Raster status failed: %s',jsonencode(reply));
            if reply.idle
                assert(reply.raster.completed,'Raster output stopped before completing the record.');
                return;
            end
            pause(0.1);
        end
        error('Raster did not finish; check imaging frame clocks and external TTL.');
    case 'stop'
        try
            reply=sendRequest(struct('action','raster_stop'),3);
        catch ME
            warning('Raster:Stop','Raster stop request failed: %s',ME.message);
            reply=struct('status','error');
        end
    otherwise
        error('Unknown raster client action.');
end

    function response=sendRequest(request,timeoutS)
        sock=java.net.DatagramSocket();
        cleanup=onCleanup(@()sock.close()); %#ok<NASGU>
        sock.setSoTimeout(round(timeoutS*1000));
        bytes=unicode2native(jsonencode(request),'UTF-8');
        address=java.net.InetAddress.getByName(host);
        sock.send(java.net.DatagramPacket(bytes,numel(bytes),address,port));
        packet=java.net.DatagramPacket(zeros(65535,1,'uint8'),65535);
        sock.receive(packet);
        data=typecast(packet.getData(),'uint8');
        response=jsondecode(native2unicode(data(1:packet.getLength())','UTF-8'));
    end
end
